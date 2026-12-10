"""Aggregate node charges and job GPU time over a half-open simulated window."""

from collections import defaultdict

SECONDS_PER_HOUR = 3600
CENTS_PER_DOLLAR = 100


def costs(sim, start: int, end: int):
    now = sim.now

    def seconds_in_window(interval_start: int, interval_end: int | None) -> int:
        if interval_end is None:
            interval_end = now
        overlap_start = max(start, interval_start)
        overlap_end = min(end, interval_end)
        return max(0, overlap_end - overlap_start)

    teams = defaultdict(lambda: {"gpu_hours": 0, "cost_usd": 0, "phases": {}})
    for row in sim.billing_intervals(start, end):
        if row["phase"] == "minimum":
            seconds = row["minimum_seconds"]
        else:
            seconds = seconds_in_window(row["started"], row["ended"])
        if seconds:
            totals = teams[row["team"]]
            hourly_cents = row["hourly_cents"]
            charge_dollars = seconds * hourly_cents / (SECONDS_PER_HOUR * CENTS_PER_DOLLAR)
            phase = row["phase"]
            totals["cost_usd"] += charge_dollars
            totals["phases"][phase] = totals["phases"].get(phase, 0) + charge_dollars
    for job in sim.job_usage_before(end):
        seconds = seconds_in_window(job["started"], job["ended"])
        if seconds:
            teams[job["team"]]["gpu_hours"] += seconds * job["gpus"] / SECONDS_PER_HOUR
    return {
        "start": start, "end": end, "teams": dict(sorted(teams.items())),
        "total_cost_usd": sum(t["cost_usd"] for t in teams.values()),
        "total_gpu_hours": sum(t["gpu_hours"] for t in teams.values()),
    }
