"""Validate a trace and replay it through the same simulator as the HTTP API."""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import json
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory

from .engine import Broker, PRIORITY, TERMINAL
from .metrics import costs

FIELDS = ("submitted_at", "team", "gpus", "estimated_minutes", "actual_minutes", "priority", "outcome")


def load_trace(path):
    records, rejected = [], []
    seen = set()
    previous = None
    inversions = 0
    with open(path, newline="", encoding="utf-8") as source:
        reader = csv.reader(source)
        if tuple(next(reader, ())) != FIELDS:
            raise ValueError("Unexpected trace header")
        for line, raw in enumerate(reader, 2):
            try:
                submitted, team, gpus, estimate, actual, priority, outcome = raw
                timestamp = datetime.fromisoformat(submitted.replace("Z", "+00:00"))
                if timestamp.tzinfo is None:
                    timestamp = timestamp.replace(tzinfo=timezone.utc)
                if timestamp.microsecond:
                    raise ValueError("Expected a timestamp with second precision")
                at = int(timestamp.timestamp())
                inversions += int(previous is not None and at < previous)
                previous = at
                gpus, estimate, actual = int(gpus), int(estimate), int(actual)
                if gpus not in (1, 2, 4, 8):
                    raise ValueError(f"unsupported GPU count {gpus}")
                if not team.strip() or min(estimate, actual) <= 0:
                    raise ValueError("Missing team or nonpositive duration")
                if priority not in PRIORITY or outcome not in TERMINAL:
                    raise ValueError("Unsupported priority or outcome")
                key = tuple(raw)
                if key in seen:
                    raise ValueError("exact duplicate")
                seen.add(key)
                records.append((at, line, team.strip(), gpus, estimate, actual, priority, outcome))
            except ValueError as error:
                rejected.append({"line": line, "reason": str(error)})
    return sorted(records), rejected, inversions


def percentile(samples, p):
    return sorted(samples)[ceil(p * len(samples)) - 1] if samples else None


def replay(records, path, *, seed, idle, policy):
    origin = records[0][0]
    broker = Broker(path, seed=seed, idle=idle, policy=policy)
    with broker.transaction() as sim:
        for at, line, team, gpus, estimate, actual, priority, outcome in records:
            sim.submit(team, str(line), gpus, estimate * 60, priority,
                       at=at - origin, execution=(actual * 60, outcome))
        sim.schedule()
        end = sim.advance()
        waits = defaultdict(list)
        for row in sim.started_jobs():
            waits[row["team"]].append((row["started"] - row["submitted"]) / 60)
        report = costs(sim, 0, end + 1)
        for team, samples in sorted(waits.items()):
            report["teams"][team]["wait_minutes"] = {
                f"p{p}": percentile(samples, p / 100) for p in (50, 90, 95, 99)
            }
        report["unfinished"] = sim.unfinished_job_count()
        report["node_statuses"] = dict(Counter(n["status"] for n in sim.inventory(active_only=False)))
        report["capacity_bursts"] = sim.state()["burst"]
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", nargs="?", default="data/01a_trace.csv")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--idle", type=int, default=300, help="Idle timeout in seconds")
    args = parser.parse_args()
    if args.idle <= 0:
        parser.error("--idle must be positive")
    records, rejected, inversions = load_trace(args.trace)
    if not records:
        parser.error("No valid trace records")
    with TemporaryDirectory() as directory:
        report = {
            "accepted": len(records), "rejected": rejected, "adjacent_inversions": inversions,
            "actual_exceeds_estimate": sum(row[5] > row[4] for row in records),
            "actual_below_estimate": sum(row[5] < row[4] for row in records),
            "actual_at_least_twice_estimate": sum(row[5] >= row[4] * 2 for row in records),
            "policies": {
                policy: replay(records, Path(directory) / f"{policy}.sqlite",
                               seed=args.seed, idle=args.idle, policy=policy)
                for policy in ("demand", "cheapest")
            },
        }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
