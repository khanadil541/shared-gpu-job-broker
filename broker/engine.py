"""Transactional event simulation. All timestamps and durations are integer seconds."""

from collections import defaultdict, deque
from collections.abc import Iterator
from contextlib import contextmanager
import heapq
from pathlib import Path
import sqlite3

from . import provider

TERMINAL = ("succeeded", "failed", "cancelled")
PRIORITY = {"low": 0, "normal": 1, "high": 2}
MAX_NODES = 10
PRIORITY_AGING_SECONDS = 15 * 60
MINIMUM_BILLING_SECONDS = 10 * 60
MAX_EVENT_BATCHES = 10_000


class Broker:
    def __init__(self, path, *, seed=42, idle=300, policy="demand", now=0):
        self.path = path
        with self.transaction() as sim:
            sim._initialize(seed, idle, policy, now)

    @contextmanager
    def transaction(self) -> Iterator["Simulation"]:
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            db.execute("BEGIN IMMEDIATE")
            yield Simulation(db)
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()


class Simulation:
    def __init__(self, db):
        self.db = db
        self.heap = None

    def rows(self, sql, args=()):
        return self.db.execute(sql, args).fetchall()

    def state(self):
        return self.rows("SELECT * FROM state")[0]

    @property
    def now(self):
        return self.state()["now"]

    def event(self, at, kind, target=None):
        event_id = self._insert_event(at, kind, target)
        if self.heap is not None:
            heapq.heappush(self.heap, (at, event_id, kind, target))

    def submit(self, team, key, gpus, estimate, priority, *, at=None, execution=None):
        now = self.now
        at = now if at is None else at
        if (not team.strip() or not key.strip() or gpus not in (1, 2, 4, 8)
                or estimate <= 0 or priority not in PRIORITY or at < now):
            raise ValueError("Invalid submission")
        status = "pending" if at > now else "queued"
        cursor = self._insert_job(team, key, gpus, estimate, priority, status, at)
        if not cursor.rowcount:
            job = self._job_by_client_key(team, key)
            if (job["gpus"], job["estimate"], job["priority"]) != (gpus, estimate, priority):
                raise ValueError("Submission key already used with a different payload")
            return job["id"], False
        job_id = cursor.lastrowid
        duration, outcome = execution or (estimate, "succeeded")
        self._store_execution(job_id, duration, outcome)
        if at > now:
            self.event(at, "arrival", job_id)
        return job_id, True

    def inventory(self, *, active_only=True):
        where = "WHERE n.ended IS NULL" if active_only else ""
        return [dict(row) for row in self.rows(f"""
            SELECT n.*, COALESCE(r.gpus, 0) AS occupied, COALESCE(q.gpus, 0) AS reserved
            FROM nodes n
            LEFT JOIN (SELECT node_id, SUM(gpus) gpus FROM jobs WHERE status='running'
                       GROUP BY node_id) r ON r.node_id=n.id
            LEFT JOIN (SELECT reserved_node, SUM(gpus) gpus FROM jobs WHERE status='queued'
                       GROUP BY reserved_node) q ON q.reserved_node=n.id
            {where} ORDER BY n.id
        """)]

    def ordered_jobs(self, now: int, last_team: str | None):
        groups = defaultdict(list)
        for job in self._unreserved_jobs():
            groups[job["team"]].append(job)

        def priority_key(job):
            wait_seconds = now - job["submitted"]
            aging_bonus = wait_seconds // PRIORITY_AGING_SECONDS
            effective_priority = PRIORITY[job["priority"]] + aging_bonus
            return -effective_priority, job["submitted"], job["id"]

        team_queues = {
            team: deque(sorted(jobs, key=priority_key))
            for team, jobs in groups.items()
        }
        teams = sorted(team_queues)
        order = deque(teams)
        if last_team is not None:
            # Resume after the last team, wrapping even if it has no queued jobs.
            teams_before_or_at_last = sum(team <= last_team for team in teams)
            order.rotate(-teams_before_or_at_last)
        while order:
            team = order.popleft()
            yield team_queues[team].popleft()
            if team_queues[team]:
                order.append(team)

    def schedule(self) -> None:
        state = self.state()
        now = state["now"]
        nodes = self.inventory()
        queued = list(self.ordered_jobs(now, state["last_team"]))

        waiting = self._allocate_ready_nodes(queued, nodes, now)
        unplaced = self._reserve_provisioning_capacity(waiting, nodes)

        if state["retry_at"] is not None:
            return
        available_slots = MAX_NODES - len(nodes)
        self._provision_new_nodes(unplaced, available_slots, state["policy"], now)

    def _allocate_ready_nodes(self, jobs, nodes, now: int):
        waiting = []
        for job in jobs:
            suitable_nodes = []
            for node in nodes:
                if node["status"] != "ready":
                    continue
                owned_by_other_team = node["occupied"] and node["team"] != job["team"]
                free_gpus = node["capacity"] - node["occupied"]
                if not owned_by_other_team and free_gpus >= job["gpus"]:
                    suitable_nodes.append(node)

            if not suitable_nodes:
                waiting.append(job)
                continue

            node = min(
                suitable_nodes, key=lambda n: (n["capacity"] - n["occupied"], n["id"])
            )
            self.start(job, node["id"], now)
            node["team"] = job["team"]
            node["occupied"] += job["gpus"]
        return waiting

    def _reserve_provisioning_capacity(self, jobs, nodes):
        unplaced = []
        for job in jobs:
            suitable_nodes = []
            for node in nodes:
                if node["status"] != "provisioning" or node["team"] != job["team"]:
                    continue
                free_gpus = node["capacity"] - node["reserved"]
                if free_gpus >= job["gpus"]:
                    suitable_nodes.append(node)

            if not suitable_nodes:
                unplaced.append(job)
                continue

            node = min(
                suitable_nodes, key=lambda n: (n["capacity"] - n["reserved"], n["id"])
            )
            self.reserve(job, node["id"])
            node["reserved"] += job["gpus"]
        return unplaced

    def _provision_new_nodes(self, jobs, slots: int, policy: str, now: int) -> None:
        while jobs and slots:
            job = jobs[0]
            waiting = jobs[1:]
            capacity, hourly_cents, packed_jobs = self._select_node_type(
                job, waiting, slots, policy
            )
            node_id = self.launch(job["team"], capacity, hourly_cents, now)
            if node_id is None:
                return
            for packed_job in packed_jobs:
                self.reserve(packed_job, node_id)

            packed_ids = {packed_job["id"] for packed_job in packed_jobs}
            jobs = [other for other in waiting if other["id"] not in packed_ids]
            slots -= 1

    def _select_node_type(self, job, waiting, slots: int, policy: str):
        demand_aware = policy == "demand"
        scarce_slots = demand_aware and len(waiting) + 1 > slots
        options = []
        for capacity, hourly_cents in provider.CATALOG:
            if capacity < job["gpus"]:
                continue

            packed_jobs = [job]
            free_gpus = capacity - job["gpus"]
            for other in waiting:
                same_team = other["team"] == job["team"]
                if same_team and other["gpus"] <= free_gpus:
                    packed_jobs.append(other)
                    free_gpus -= other["gpus"]

            cost_score = hourly_cents
            if demand_aware:
                reserved_gpus = capacity - free_gpus
                cost_score = hourly_cents / reserved_gpus

            slot_score = 0
            if scarce_slots:
                slot_score = -len(packed_jobs)

            rank = (slot_score, cost_score, hourly_cents, capacity)
            options.append((rank, packed_jobs))

        best_rank, packed_jobs = min(options, key=lambda option: option[0])
        _, _, hourly_cents, capacity = best_rank
        return capacity, hourly_cents, packed_jobs

    def reserve(self, job, node_id):
        self._reserve_job(job["id"], node_id)
        self._set_last_team(job["team"])

    def launch(self, team, capacity, cents, now):
        state = self.state()
        attempt = state["attempts"] + 1
        outage, delay, fails = provider.launch(
            state["seed"], attempt, state["burst"], now, state["outage_until"]
        )
        new_burst = outage > state["outage_until"]
        self._record_launch_attempt(attempt, outage, new_burst)
        if delay is None:
            failures = state["consecutive_failures"] + 1
            at = now + provider.retry_delay(state["seed"], failures, attempt)
            self._record_retry(at, failures)
            self.event(at, "retry")
            return None
        self._reset_launch_failures()
        node_id = self._insert_provisioning_node(team, capacity, cents, now)
        self.phase(node_id, team, "startup", now)
        self.event(now + delay, "startup_failed" if fails else "ready", node_id)
        return node_id

    def phase(self, node_id, team, phase, now):
        self._close_billing_phase(node_id, now)
        self._open_billing_phase(node_id, team, phase, now)

    def start(self, job, node_id, now):
        node = self._node(node_id)
        if node["idle_since"] is not None:
            self.phase(node_id, job["team"], "running", now)
        self._assign_node_team(node_id, job["team"])
        self._mark_job_running(job["id"], node_id, now)
        self._set_last_team(job["team"])
        # Executor reads duration only after placement. The scheduler never queries execution.
        duration = self._execution_duration(job["id"])
        self.event(now + duration, "complete", job["id"])

    def idle(self, node_id, team, now):
        self._set_idle_since(node_id, now)
        self.phase(node_id, team, "idle", now)
        self.event(now + self.state()["idle"], "idle", node_id)

    def finish(self, job, status, now):
        self._mark_job_finished(job["id"], status, now)
        node_id = job["node_id"]
        if node_id is not None and not self._has_running_jobs(node_id):
            self.idle(node_id, job["team"], now)

    def cancel(self, job_id):
        job = self.job(job_id)
        if job is None:
            return False
        if job["status"] not in TERMINAL:
            self.finish(job, "cancelled", self.now)
            self._delete_job_events(job_id)
            self.schedule()
        return True

    def job(self, job_id):
        result = self.rows("SELECT * FROM jobs WHERE id=?", (job_id,))
        return result[0] if result else None

    def retire(self, node, status, now):
        self._mark_node_ended(node["id"], status, now)
        self._close_billing_phase(node["id"], now)
        lifetime_seconds = now - node["launched"]
        shortfall = max(0, MINIMUM_BILLING_SECONDS - lifetime_seconds)
        if shortfall:
            self._record_billing_minimum(node["id"], node["team"], now, shortfall)

    def handle(self, now, kind, target):
        if kind == "arrival":
            self._queue_pending_job(target)
        elif kind == "retry":
            self._clear_retry(now)
        elif kind == "complete":
            job = self.job(target)
            if job["status"] == "running":
                outcome = self._execution_outcome(target)
                self.finish(job, outcome, now)
        else:
            node = self._node(target)
            if kind == "ready":
                self._mark_node_ready(target)
                self.idle(target, node["team"], now)
                for job in self._jobs_reserved_on(target):
                    self.start(job, target, now)
            elif kind == "startup_failed":
                self._release_reservations(target)
                self.retire(node, "failed", now)
            elif (kind == "idle" and node["status"] == "ready" and node["idle_since"] is not None
                  and node["idle_since"] + self.state()["idle"] == now
                  and not self._has_running_jobs(target)):
                self.retire(node, "terminated", now)

    def advance(self, until: int | None = None, *, batches: int = MAX_EVENT_BATCHES) -> int:
        """Process at most batches timestamps. Same-time events precede scheduling."""
        if until is not None and until < self.now:
            raise ValueError("Clock cannot move backwards")
        self.heap = self._pending_events()
        heapq.heapify(self.heap)
        try:
            processed = 0
            while self.heap and processed < batches:
                now = self.heap[0][0]
                if until is not None and now > until:
                    break
                self._set_clock(now)
                # Reap after scheduling so a ready node can be reused at the deadline.
                idle_events = []
                while self.heap and self.heap[0][0] == now:
                    _, event_id, kind, target = heapq.heappop(self.heap)
                    self._delete_event(event_id)
                    if kind == "idle":
                        idle_events.append(target)
                    else:
                        self.handle(now, kind, target)
                self.schedule()
                for target in idle_events:
                    self.handle(now, "idle", target)
                if idle_events:
                    self.schedule()
                processed += 1
            if until is not None and (not self.heap or self.heap[0][0] > until):
                self._set_clock(until)
            return self.now
        finally:
            self.heap = None

    # Jobs

    def list_jobs(self, status: str | None = None):
        if status is None:
            return self.rows("SELECT * FROM jobs ORDER BY id DESC")
        return self.rows("SELECT * FROM jobs WHERE status=? ORDER BY id DESC", (status,))

    def started_jobs(self):
        return self.rows("SELECT team,submitted,started FROM jobs WHERE started IS NOT NULL")

    def unfinished_job_count(self) -> int:
        return self.rows(
            "SELECT COUNT(*) FROM jobs WHERE status IN ('pending','queued','running')"
        )[0][0]

    def _reserve_job(self, job_id, node_id):
        self.db.execute("UPDATE jobs SET reserved_node=? WHERE id=?", (node_id, job_id))

    def _insert_job(self, team, key, gpus, estimate, priority, status, at):
        return self.db.execute(
            """INSERT INTO jobs(team, client_key, gpus, estimate, priority, status, submitted)
               VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(team, client_key) DO NOTHING""",
            (team, key, gpus, estimate, priority, status, at),
        )

    def _job_by_client_key(self, team, key):
        return self.rows("SELECT * FROM jobs WHERE team=? AND client_key=?", (team, key))[0]

    def _store_execution(self, job_id, duration, outcome):
        self.db.execute("INSERT INTO execution VALUES (?, ?, ?)", (job_id, duration, outcome))

    def _unreserved_jobs(self):
        return self.rows("SELECT * FROM jobs WHERE status='queued' AND reserved_node IS NULL")

    def _mark_job_running(self, job_id, node_id, now):
        self.db.execute(
            "UPDATE jobs SET status='running', started=?, node_id=?, reserved_node=NULL WHERE id=?",
            (now, node_id, job_id),
        )

    def _mark_job_finished(self, job_id, status, now):
        self.db.execute(
            "UPDATE jobs SET status=?, ended=?, reserved_node=NULL WHERE id=?",
            (status, now, job_id),
        )

    def _has_running_jobs(self, node_id):
        return bool(self.rows("SELECT 1 FROM jobs WHERE node_id=? AND status='running'", (node_id,)))

    def _execution_duration(self, job_id):
        return self.rows("SELECT duration FROM execution WHERE job_id=?", (job_id,))[0][0]

    def _execution_outcome(self, job_id):
        return self.rows("SELECT outcome FROM execution WHERE job_id=?", (job_id,))[0][0]

    def _queue_pending_job(self, job_id):
        self.db.execute(
            "UPDATE jobs SET status='queued' WHERE id=? AND status='pending'", (job_id,)
        )

    def _jobs_reserved_on(self, node_id):
        return self.rows(
            "SELECT * FROM jobs WHERE reserved_node=? AND status='queued' ORDER BY id",
            (node_id,),
        )

    def _release_reservations(self, node_id):
        self.db.execute("UPDATE jobs SET reserved_node=NULL WHERE reserved_node=?", (node_id,))

    # Nodes

    def _insert_provisioning_node(self, team, capacity, cents, now):
        return self.db.execute(
            """INSERT INTO nodes(capacity, hourly_cents, status, team, launched)
               VALUES (?, ?, 'provisioning', ?, ?)""",
            (capacity, cents, team, now),
        ).lastrowid

    def _node(self, node_id):
        return self.rows("SELECT * FROM nodes WHERE id=?", (node_id,))[0]

    def _assign_node_team(self, node_id, team):
        self.db.execute("UPDATE nodes SET team=?, idle_since=NULL WHERE id=?", (team, node_id))

    def _set_idle_since(self, node_id, now):
        self.db.execute("UPDATE nodes SET idle_since=? WHERE id=?", (now, node_id))

    def _mark_node_ready(self, node_id):
        self.db.execute("UPDATE nodes SET status='ready' WHERE id=?", (node_id,))

    def _mark_node_ended(self, node_id, status, now):
        self.db.execute("UPDATE nodes SET ended=?, status=? WHERE id=?", (now, status, node_id))

    # Events

    def next_event_time(self) -> int | None:
        return self.rows("SELECT MIN(at) FROM events")[0][0]

    def _insert_event(self, at, kind, target):
        return self.db.execute(
            "INSERT INTO events(at, kind, target) VALUES (?, ?, ?)", (at, kind, target)
        ).lastrowid

    def _delete_job_events(self, job_id):
        self.db.execute(
            "DELETE FROM events WHERE target=? AND kind IN ('arrival','complete')", (job_id,)
        )

    def _pending_events(self):
        return [tuple(row) for row in self.rows("SELECT at,id,kind,target FROM events")]

    def _delete_event(self, event_id):
        self.db.execute("DELETE FROM events WHERE id=?", (event_id,))

    # Billing

    def billing_intervals(self, start: int, end: int):
        return self.rows("""
            SELECT b.*, n.hourly_cents FROM billing b JOIN nodes n ON n.id=b.node_id
            WHERE b.started < ? AND (b.ended IS NULL OR b.ended >= ?)
        """, (end, start))

    def job_usage_before(self, end: int):
        return self.rows("SELECT team,gpus,started,ended FROM jobs WHERE started < ?", (end,))

    def _open_billing_phase(self, node_id, team, phase, now):
        self.db.execute(
            "INSERT INTO billing(node_id,team,phase,started) VALUES (?,?,?,?)",
            (node_id, team, phase, now),
        )

    def _close_billing_phase(self, node_id, now):
        self.db.execute("UPDATE billing SET ended=? WHERE node_id=? AND ended IS NULL", (now, node_id))

    def _record_billing_minimum(self, node_id, team, now, shortfall):
        self.db.execute(
            """INSERT INTO billing(node_id,team,phase,started,ended,minimum_seconds)
               VALUES (?,?,'minimum',?,?,?)""",
            (node_id, team, now, now, shortfall),
        )

    # Simulation state

    def _initialize(self, seed, idle, policy, now):
        for statement in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if statement.strip():
                self.db.execute(statement)
        self.db.execute(
            "INSERT OR IGNORE INTO state(id, now, seed, idle, policy) VALUES (1, ?, ?, ?, ?)",
            (now, seed, idle, policy),
        )

    def _set_last_team(self, team):
        self.db.execute("UPDATE state SET last_team=? WHERE id=1", (team,))

    def _record_launch_attempt(self, attempt, outage, new_burst):
        self.db.execute(
            "UPDATE state SET attempts=?, outage_until=?, burst=burst+? WHERE id=1",
            (attempt, outage, int(new_burst)),
        )

    def _record_retry(self, at, failures):
        self.db.execute(
            "UPDATE state SET retry_at=?, consecutive_failures=? WHERE id=1", (at, failures)
        )

    def _reset_launch_failures(self):
        self.db.execute("UPDATE state SET consecutive_failures=0 WHERE id=1")

    def _clear_retry(self, now):
        self.db.execute("UPDATE state SET retry_at=NULL WHERE id=1 AND retry_at=?", (now,))

    def _set_clock(self, now):
        self.db.execute("UPDATE state SET now=? WHERE id=1", (now,))
