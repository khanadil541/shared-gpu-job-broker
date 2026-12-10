# Shared GPU Job Broker

A cost-aware GPU job broker that accepts jobs from multiple teams, schedules them onto rented GPU nodes, manages infrastructure lifecycle, and attributes infrastructure costs to individual teams.

The application uses a discrete-event simulation engine, allowing hours or days of workload execution to be simulated in seconds without real-world waiting.

The HTTP API and CSV workload replay share the same Python simulation engine and SQLite database schema. An interactive React dashboard provides visibility into job queues, node allocation, simulated time, and infrastructure costs.

## Features

- Job submission with idempotency support.
- Automatic GPU node provisioning and allocation.
- Demand-aware scheduling and node packing.
- Team fairness through round-robin scheduling and priority aging.
- Concurrent workload isolation between teams.
- Provider capacity shortage handling with exponential backoff and jitter.
- Node startup failure recovery.
- Configurable idle node termination.
- Queued and running job cancellation.
- Restart-safe simulation state.
- Team-wise GPU-hour and infrastructure cost reporting.
- Deterministic CSV workload replay.
- Scheduling policy comparison.
- Interactive simulation dashboard.

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend | React, TypeScript, Vite |
| Backend | Python, FastAPI |
| Database | SQLite |
| Simulation | Discrete-event simulation using Python `heapq` |
| Automated testing | Pytest |
| Browser smoke testing | Headless Chromium |
| API documentation | OpenAPI / Swagger |

## Architecture

```text
  React Dashboard          CSV Trace Replay
         |                         |
         v                         |
      FastAPI                      |
         |                         |
         +------------+------------+
                      |
                      v
              Simulation Engine
                      |
         +------------+------------+
         |            |            |
         v            v            v
     Scheduler    Fake Provider   Event
                                  Processing
         |            |            |
         +------------+------------+
                      |
                      v
                Billing Logic
                      |
                      v
                    SQLite
                      |
         +------------+------------+
         |            |            |
        Jobs        Nodes        Events
         |            |            |
         +------------+------------+
                      |
             Billing Intervals
             Simulation State
```

The simulation engine is shared between the HTTP API and the workload replay utility. This ensures that both interfaces use the same scheduling, lifecycle, and billing rules.

SQLite is the source of truth for simulation state, jobs, nodes, pending events, and billing history.

## Run Locally

### Prerequisites

- Python 3.10+
- Node.js 20.19+ or 22.12+
- npm
- Git

### Installation and Startup

git clone https://github.com/khanadil541/shared-gpu-job-broker.git
cd shared-gpu-job-broker

python3 -m venv .venv
source .venv/bin/activate

python -m pip install -r requirements.txt

npm --prefix frontend ci
npm --prefix frontend run build

python -m uvicorn broker.api:app

From the project root:

```bash
python3 -m venv .venv
source .venv/bin/activate

python -m pip install -r requirements.txt

npm --prefix frontend ci
npm --prefix frontend run build

python -m uvicorn broker.api:app
```

Once the application starts:

- Dashboard: `http://127.0.0.1:8000`
- Interactive API documentation: `http://127.0.0.1:8000/docs`

The backend serves the production frontend build, so a separate frontend server is not required.

### Frontend Development

Keep Uvicorn running on port 8000 and start the Vite development server:

```bash
npm --prefix frontend run dev
```

Vite proxies `/api` requests to the backend.

Then follow the installation instructions above.

The bundle preserves the source code and incremental Git commit history.

## Configuration

| Environment variable | Default | Description |
|---|---|---|
| `BROKER_DB` | `broker.sqlite` | SQLite database file |
| `BROKER_IDLE_SECONDS` | `300` | Idle node termination timeout in seconds |
| `BROKER_SEED` | `42` | Random seed for provider simulation |

The seed and idle timeout are initialized when a database is created and persist across restarts.

To start a fresh simulation, point `BROKER_DB` to a new database file.

For example:

```bash
BROKER_DB=fresh.sqlite \
BROKER_IDLE_SECONDS=300 \
BROKER_SEED=42 \
python -m uvicorn broker.api:app
```

## Cloud Provider Model

The fake cloud provider supports the following node types:

| Node type | GPU capacity | Hourly cost |
|---|---:|---:|
| `gpu-s` | 1 | $1.00 |
| `gpu-m` | 4 | $4.50 |
| `gpu-l` | 8 | $8.50 |

Provider constraints:

- A maximum of 10 provisioning or ready nodes may exist simultaneously.
- Successful nodes take between 4 and 8 simulated minutes to become ready.
- Approximately 3% of accepted launches fail during startup.
- Startup failures are reported after 15 simulated minutes.
- Capacity shortages occur in simulated bursts.
- Billing starts when a launch is accepted.
- Billing is calculated per second with a minimum charge of 10 minutes per node.

Interruptible nodes are intentionally excluded from the implementation.

## Job Lifecycle

Jobs submitted through the HTTP API follow this lifecycle:

```text
                   Submitted
                       |
                       v
                     Queued
                       |
              +--------+--------+
              |                 |
              v                 v
           Running          Cancelled
              |
      +-------+-------+
      |       |       |
      v       v       v
  Succeeded Failed Cancelled
```

A queued job may have a reservation on a provisioning node.

Reservations prevent the same future GPU capacity from being allocated to multiple jobs.

Jobs can be cancelled while queued or running. Cancellation releases any associated reservation or occupied GPU capacity.

Repeated cancellation requests return the existing terminal state.

For interactive HTTP submissions, the estimated duration is also used as the simulated execution duration, and jobs succeed unless cancelled.

For workload replay, execution duration and outcome are determined by the supplied trace. The scheduler does not use the actual execution duration when making placement decisions.

## Simulated Clock

The application uses discrete-event simulation rather than real-time execution.

The simulated clock is stored as an integer representing elapsed virtual seconds. Pending events are persisted in SQLite and loaded into a min-heap ordered by timestamp and event ID.

Examples of scheduled events include:

- Future job arrivals.
- Node readiness.
- Node startup failure.
- Provider capacity retry.
- Job completion.
- Idle node termination.

Instead of incrementing the clock every second, the simulation advances directly to the next relevant event timestamp.

For example:

```text
Time 0s       Job submitted and node launched
Time 300s     Node becomes ready
Time 300s     Job starts running
Time 2100s    Job completes
Time 2400s    Idle timeout expires
Time 2400s    Node terminates
```

This entire 40-minute lifecycle can be simulated without waiting for 40 real minutes.

### Dashboard Clock Controls

| Control | Behaviour |
|---|---|
| Next event | Processes the next distinct event timestamp |
| +10 minutes | Advances the clock by 600 seconds, processing intermediate events |
| Run to idle | Processes pending events, including idle node termination |

Each clock request processes at most 10,000 distinct event timestamps to bound the amount of work performed in a single request.

If additional events remain after this limit, subsequent requests can continue the simulation.

The simulated clock does not advance automatically with real-world time.

## HTTP API

Interactive API documentation is available at `/docs`.

| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/jobs` | Submit a job |
| GET | `/api/jobs` | List jobs |
| GET | `/api/jobs/{id}` | Retrieve an individual job |
| POST | `/api/jobs/{id}/cancel` | Cancel a job |
| GET | `/api/nodes` | List nodes |
| GET | `/api/costs` | Retrieve team-wise cost reports |
| GET | `/api/state` | Retrieve the dashboard snapshot |
| POST | `/api/clock` | Advance the simulated clock |

### Submit a Job

```bash
curl -X POST http://127.0.0.1:8000/api/jobs \
  -H "Content-Type: application/json" \
  -d '{
    "team": "vision",
    "client_key": "vision-job-001",
    "gpus": 2,
    "estimated_seconds": 1800,
    "priority": "normal"
  }'
```

Supported GPU requests are 1, 2, 4, and 8.

The estimated duration must be a positive integer in seconds, up to one year.

Supported priorities are `low`, `normal`, and `high`.

Idempotency is scoped to the combination of team and client key.

- `201`: New job created.
- `200`: Existing job returned for the same team, key, and payload.
- `409`: Existing key reused with a different payload.

### List Jobs

```bash
curl http://127.0.0.1:8000/api/jobs
```

Filter by lifecycle status:

```bash
curl "http://127.0.0.1:8000/api/jobs?status=queued"
```

### Retrieve a Job

```bash
curl http://127.0.0.1:8000/api/jobs/1
```

The response includes the job's simulated waiting time in seconds.

### Cancel a Job

```bash
curl -X POST http://127.0.0.1:8000/api/jobs/1/cancel
```

Queued and running jobs can be cancelled.

### List Nodes

```bash
curl http://127.0.0.1:8000/api/nodes
```

Include failed and terminated nodes:

```bash
curl "http://127.0.0.1:8000/api/nodes?include_history=true"
```

### Cost Report

```bash
curl http://127.0.0.1:8000/api/costs
```

Retrieve costs for a specific simulated time window:

```bash
curl "http://127.0.0.1:8000/api/costs?start=0&end=3600"
```

The report includes per-team GPU-hours and USD costs split by billing phase.

Time windows are half-open intervals `[start, end)` expressed in simulated seconds.

The default window is `[0, now + 1)` to include minimum billing adjustments posted exactly at the current simulated second.

Usage accrues only through the current simulated clock.

### Dashboard Snapshot

```bash
curl http://127.0.0.1:8000/api/state
```

The snapshot includes job, node, clock, cost, and ready-capacity utilization information.

Ready-capacity utilization is calculated as occupied GPUs divided by ready GPU capacity.

### Advance the Clock

Process the next event timestamp:

```bash
curl -X POST http://127.0.0.1:8000/api/clock \
  -H "Content-Type: application/json" \
  -d '{"mode":"step"}'
```

Advance by 10 simulated minutes:

```bash
curl -X POST http://127.0.0.1:8000/api/clock \
  -H "Content-Type: application/json" \
  -d '{"mode":"advance","seconds":600}'
```

Process pending events through idle termination:

```bash
curl -X POST http://127.0.0.1:8000/api/clock \
  -H "Content-Type: application/json" \
  -d '{"mode":"drain"}'
```

Clock responses include `now` and `next_event`.

## Scheduling Strategy

### Placement

The scheduler follows three main stages:

1. Allocate jobs to existing ready nodes.
2. Reserve available capacity on provisioning nodes.
3. Provision new nodes when existing capacity is insufficient.

Ready nodes are selected using a best-fit strategy, preferring the node with the smallest sufficient free GPU capacity.

Provisioning reservations allow compatible jobs to share a node that has already been requested, avoiding unnecessary additional launches.

A job must fit entirely on one node. Jobs are not distributed across multiple nodes.

### Demand-Aware Provisioning

When launching a new node, the scheduler considers compatible queued jobs from the same team.

The policy greedily packs compatible jobs and compares candidate node types using hourly cost per reserved GPU.

When the number of unplaced jobs exceeds the remaining node slots, the policy prioritizes packing more jobs before comparing cost.

This balances:

- Infrastructure cost.
- GPU utilization.
- Available node slots.
- Current queued demand.

The policy does not assume knowledge of future job arrivals or actual execution durations.

### Baseline Policy

The alternative policy selects the cheapest sufficiently large node when a new launch is required.

It retains existing-node reuse and provisioning reservations but does not use the same demand-aware node selection strategy.

Both policies use the same simulation engine and workload.

## Fairness and Priority

Fairness is implemented using team round-robin scheduling combined with priority aging.

The scheduler persists the last team that received a placement or reservation and starts subsequent scheduling rounds after that team.

Within each team, jobs are ordered by effective priority.

| Priority | Base score |
|---|---:|
| Low | 0 |
| Normal | 1 |
| High | 2 |

Effective priority is calculated as:

```text
effective_priority = base_priority + floor(wait_seconds / 900)
```

Every 15 simulated minutes of waiting adds one priority point.

Jobs with equal effective priority are ordered oldest first.

High-priority jobs do not interrupt running jobs.

This approach improves scheduling fairness without introducing preemption or checkpointing complexity. However, it does not guarantee bounded waiting times, particularly for large jobs competing with a continuous stream of smaller jobs.

## Team Isolation

Concurrent jobs and provisioning reservations on a node must belong to the same team.

This decision addresses the security stakeholder's concern about simultaneous cross-team workload placement.

An idle node may be reused by another team. Sequential reuse assumes instantaneous data cleanup before the new team begins execution.

This is a simulation assumption, not a real infrastructure security guarantee. A production implementation would require explicit cleanup and isolation controls.

## Provider Failure Handling

### Capacity Unavailable

The fake provider simulates capacity outages lasting between 3 and 8 minutes.

During an outage:

- Jobs remain queued.
- Existing ready capacity can continue serving jobs.
- Existing provisioning capacity can still receive compatible reservations.
- New launches are retried using a shared exponential backoff with jitter.
- Retry delay is capped at 300 seconds.

A shared retry mechanism avoids repeatedly attempting new launches while the provider is unavailable.

### Startup Failure

Approximately 3% of accepted node launches fail after 15 simulated minutes.

When a startup failure occurs:

- The node is marked as failed.
- Associated reservations are released.
- Reserved jobs become eligible for rescheduling.
- Billing for the failed node is closed.

Infrastructure startup failures do not automatically mark the associated jobs as failed.

## Idle Node Management

Nodes without running jobs become idle.

An idle termination event is scheduled using the configured idle timeout, which defaults to five minutes.

Before terminating a node, the simulation verifies that:

- The node is still ready.
- The current idle deadline matches the scheduled event.
- No jobs are running on the node.

This prevents stale idle events from terminating nodes that have been reused.

At the same simulated timestamp, arrivals and completions are processed before scheduling and idle termination. This gives the scheduler an opportunity to reuse an available node before releasing it.

Cancelling the last reservation on a provisioning node does not immediately terminate the node. It remains available for compatible reservations and subsequent reuse.

## Billing and Cost Attribution

Infrastructure billing begins when the provider accepts a node launch and ends when the node is retired.

Billing is calculated using the node's hourly rate and the elapsed simulated time.

```text
cost = hourly_rate × elapsed_seconds / 3600
```

### Billing Phases

| Phase | Attributed team |
|---|---|
| Startup | Team responsible for provisioning |
| Running | Team currently running jobs |
| Idle | Last team using the node |
| Minimum billing adjustment | Last node owner |

Billing intervals are persisted when a node transitions between phases.

This provides historical cost attribution without requiring per-second billing updates.

### Minimum Billing

Each node has a minimum billing duration of 600 seconds.

At retirement:

```text
minimum_adjustment_seconds = max(0, 600 - node_lifetime_seconds)
```

Any remaining minimum charge is recorded as a one-time adjustment attributed to the last node owner.

While a node is alive, the dashboard displays accrued cost. The final minimum adjustment is posted when the node is retired.

### GPU-Hours

GPU-hours measure actual job resource usage rather than provisioned node capacity.

```text
GPU-hours = requested_GPUs × execution_seconds / 3600
```

For example, a job requesting four GPUs and running for 30 minutes consumes two GPU-hours.

Execution time from failed and cancelled jobs is included.

Startup and idle periods contribute to infrastructure cost but do not contribute to job GPU-hours.

## Persistence and Restart Safety

SQLite stores:

- Job records and lifecycle state.
- Node records and ownership.
- GPU reservations.
- Pending simulation events.
- Job execution information.
- Billing intervals and minimum billing adjustments.
- Simulated clock.
- Provider retry and random simulation state.
- Scheduling fairness state.

Each API request that reads or changes simulation state uses a SQLite `BEGIN IMMEDIATE` transaction.

This serializes operations affecting:

- Node capacity limits.
- GPU allocations.
- Job idempotency.
- Job cancellation.
- Simulated clock.
- Billing.

Each clock advance loads pending events into a min-heap ordered by timestamp and event ID.

Events are inserted and consumed transactionally. If a transaction fails, its changes are rolled back.

After a service restart, the simulation resumes from the last committed clock and reconstructs pending events from SQLite. Previously launched nodes, reservations, and billing history remain available.

### Transaction Trade-Off

Read requests also acquire SQLite's writer reservation. Consequently, frequent dashboard reads may contend with mutation requests.

A clock advancement request commits as a single transaction, which simplifies consistency and recovery but can increase lock duration for large workloads.

For the assessment workload, this design prioritizes correctness and operational simplicity over distributed scalability.

## Frontend Dashboard

The React dashboard provides:

- Job submission.
- Job lifecycle and waiting-time visibility.
- Job cancellation.
- GPU node inventory.
- Provisioning reservations.
- Occupied and available GPU capacity.
- Ready-capacity utilization.
- Team-wise GPU-hours.
- Startup, running, idle, and minimum billing costs.
- Simulated clock controls.
- API error feedback.

The dashboard retrieves a state snapshot on initial load, manual refresh, and after each user action.

A responsive layout supports desktop and mobile screens.

## Automated Tests

Run the backend test suite:

```bash
python -m pytest -q
```

Run the production frontend build:

```bash
npm --prefix frontend run build
```

### Verification Results

The implementation was verified with:

- Python 3.14.4.
- Node.js 26.13.1.
- 15 passing Pytest tests.
- Successful production frontend build.

A headless Chromium smoke test against Uvicorn exercised:

- Mobile layout.
- Job submission.
- Provisioning reservations.
- Cancellation.
- Clock controls.
- Job completion.
- Billing.
- API error feedback.

During the readability refactor:

- All 15 tests passed before and after the changes.
- The OpenAPI schema remained identical.
- Full replay JSON output for both provisioning policies matched byte for byte.

Some pinned framework dependencies emit deprecation warnings on Python 3.14.

## Workload Replay

The supplied synthetic workload can be replayed using:

```bash
python -m broker.replay data/01a_trace.csv --seed 42 --idle 300
```

The replay utility evaluates both demand-aware and cheapest-node provisioning policies.

### Data Validation and Normalization

The supplied CSV contains 494 data rows.

| Metric | Count |
|---|---:|
| Total data rows | 494 |
| Accepted jobs | 479 |
| Rejected duplicate rows | 13 |
| Rejected unsupported GPU requests | 2 |
| Total rejected rows | 15 |

The trace does not provide client-supplied idempotency keys. Therefore, the first occurrence of each exact row is retained.

This assumption carries a risk of merging genuinely identical submissions.

Rejected duplicate line numbers:

```text
42, 117, 147, 160, 189, 194, 226,
228, 286, 290, 360, 453, 464
```

Lines 88 and 393 requested 3 and 16 GPUs respectively and were rejected.

Line numbers include the CSV header.

Fifteen rows contain numeric UTC offsets. Timestamp parsing respects those offsets and treats timezone-free timestamps as UTC.

After normalization, the source contains 15 adjacent chronological reversals.

Replay sorts jobs by normalized timestamp and uses the original source line number to break ties.

### Estimated vs Actual Execution Duration

| Observation | Jobs |
|---|---:|
| Actual duration exceeded estimate | 251 |
| Actual duration below estimate | 209 |
| Actual duration matched estimate | 19 |
| Actual duration at least twice the estimate | 70 |

Approximately 52.4% of accepted jobs exceeded their estimated duration.

This demonstrates why scheduling decisions should not assume that estimated completion times are exact.

Failed and cancelled trace jobs execute for their recorded actual duration before transitioning to their recorded terminal state.

The scheduler does not use actual durations or outcomes to make placement decisions.

## Replay Results

### Demand-Aware Provisioning

Configuration:

- Seed: 42.
- Idle timeout: 300 seconds.
- Accepted jobs: 479.
- Maximum active nodes: 10.

Waiting times are nearest-rank percentiles measured from submission to execution start, expressed in minutes.

| Team | P50 | P90 | P95 | P99 | GPU-hours | Cost (USD) |
|---|---:|---:|---:|---:|---:|---:|
| Forecast | 0.00 | 8.45 | 11.90 | 25.05 | 167.58 | 278.44 |
| NLP | 5.68 | 12.03 | 14.53 | 25.33 | 365.65 | 495.41 |
| Platform | 0.00 | 7.93 | 84.93 | 133.00 | 192.85 | 446.82 |
| Speech | 6.92 | 17.58 | 29.48 | 105.70 | 985.60 | 1,127.40 |
| Vision | 54.67 | 134.78 | 142.70 | 149.03 | 381.42 | 654.15 |
| **Total** | — | — | — | — | **2,093.10** | **3,002.21** |

### Job Outcomes

Both provisioning policies processed the complete accepted workload.

| Outcome | Jobs |
|---|---:|
| Succeeded | 432 |
| Failed | 30 |
| Cancelled | 17 |
| Unfinished | 0 |
| **Total** | **479** |

## Scheduling Policy Comparison

| Metric | Demand-aware | Cheapest |
|---|---:|---:|
| Accepted jobs | 479 | 479 |
| Unfinished jobs | 0 | 0 |
| GPU-hours | 2,093.10 | 2,093.10 |
| Infrastructure cost | $3,002.21 | $3,185.18 |
| Failed node startups | 5 | 3 |
| Vision P95 wait | 142.70 min | 179.43 min |
| Platform P95 wait | 84.93 min | 6.82 min |
| Speech P95 wait | 29.48 min | 20.57 min |

Demand-aware provisioning reduced total infrastructure cost by **$182.96**, representing a **5.74% reduction** compared with the baseline.

### Waiting-Time Comparison

| Team | Demand P50 | Cheapest P50 | Demand P95 | Cheapest P95 |
|---|---:|---:|---:|---:|
| Forecast | 0.00 | 0.00 | 11.90 | 12.97 |
| NLP | 5.68 | 5.48 | 14.53 | 13.75 |
| Platform | 0.00 | 0.00 | 84.93 | 6.82 |
| Speech | 6.92 | 6.20 | 29.48 | 20.57 |
| Vision | 54.67 | 57.02 | 142.70 | 179.43 |

All waiting times are expressed in minutes.

### Analysis

Demand-aware provisioning achieved lower infrastructure costs while processing the same workload and consuming the same number of GPU-hours.

However, the cost improvement was not accompanied by universally better waiting times.

Vision's P95 waiting time improved from 179.43 to 142.70 minutes. Platform and Speech experienced worse tail waiting times.

Four of the five teams achieved median waiting times below 10 minutes. Vision did not.

The results demonstrate a trade-off between infrastructure cost, node packing, workload isolation, and scheduling latency.

The shared seed and idle timeout make each policy run reproducible. However, changing the launch sequence can change provider failure draws and timing. The observed cost difference therefore includes provider timing effects and should not be attributed entirely to the provisioning heuristic.

This single replay does not establish a 10-minute job-start guarantee or prove that demand-aware provisioning is universally superior.

A stronger comparison would evaluate multiple random seeds, idle timeout configurations, and workload distributions.

## Stakeholder Trade-Offs

The assessment describes competing stakeholder expectations. The implementation addresses them as follows:

| Stakeholder | Design response |
|---|---|
| ML engineers | Ready-node reuse, provisioning reservations, priority aging |
| Finance | Demand-aware provisioning, idle termination, team-wise cost attribution |
| Security | Concurrent single-team node ownership |
| Platform team | Deterministic simulation, automatic retry, transactional persistence, minimal infrastructure dependencies |

The implementation prioritizes correctness, cost visibility, recoverability, and operational simplicity.

The 10-minute start expectation is treated as a performance objective rather than a guaranteed service-level agreement.

## Assumptions

- GPU resources are represented as countable units.
- A job executes entirely on one node.
- Concurrent jobs and reservations on a node belong to one team.
- Sequential cross-team reuse assumes instantaneous data cleanup.
- HTTP-submitted jobs use their estimated duration as their simulated execution duration.
- Trace execution durations and outcomes are unavailable to scheduling decisions.
- High-priority jobs do not preempt running jobs.
- Exact duplicate trace rows represent duplicate submissions.
- Timezone-free trace timestamps are interpreted as UTC.
- The last node owner is responsible for idle cost and minimum billing adjustments.
- Simulation time advances only through explicit clock operations or workload replay.

## Limitations and Scope

The implementation is intentionally a local simulator rather than a production GPU orchestration platform.

The following capabilities were excluded to keep the assessment focused:

- Interruptible GPU nodes.
- Real cloud provider integration.
- Authentication and authorization.
- External job completion callbacks.
- Job checkpointing and preemption.
- Distributed scheduling.
- Pagination for large datasets.
- Real-time dashboard streaming.
- Production-scale load testing.

Scheduling remains opportunistic. A continuous stream of smaller jobs may delay larger jobs despite priority aging.

SQLite provides simple transactional consistency but serializes writes. Large simulation requests may delay concurrent operations.

The simulated security model represents placement isolation rather than actual infrastructure-level data protection.

## Future Improvements

Given additional development time, the following improvements would be prioritized:

1. **Large-job fairness:** Evaluate capacity reservations for aged large jobs to reduce starvation risk.
2. **Latency-aware provisioning:** Consider queue age and team latency objectives alongside infrastructure cost.
3. **Multi-seed evaluation:** Compare provisioning policies across multiple seeds and workload distributions.
4. **Adaptive idle management:** Adjust idle retention based on demand, minimum billing, and startup latency.
5. **Background simulation processing:** Process large event workloads in smaller transaction batches and expose progress.
6. **Production observability:** Introduce structured metrics, logs, retry monitoring, and scheduling alerts.
7. **Interruptible nodes:** Model interruption notices, workload recovery, and cost trade-offs.

The immediate priority would be improving large-job waiting times without sacrificing the infrastructure cost benefits observed in the replay.

## AI Usage

I used ChatGPT for requirement analysis, architecture discussions, scheduling and billing design, implementation review, and understanding the simulation lifecycle.

OpenAI Codex assisted with implementation, refactoring, automated tests, workload replay analysis, and documentation.

I manually exercised the application through the dashboard to understand and verify job submission, node provisioning, reservations, cancellation, provider retries, simulated clock advancement, idle termination, and billing behaviour.

## Assessment Time

- **Started:** [Actual date and time, IST]
- **Finished:** [Actual date and time, IST]
- **Total active working time:** [Actual hours and minutes, including AI-assisted work]
- **Time-cap deviation:** [None, or actual additional time spent]

## Conclusion

The Shared GPU Job Broker demonstrates a restart-safe, cost-aware scheduling service with a deterministic simulation engine and an interactive frontend.

The implementation processes the complete accepted synthetic workload, provides team-level infrastructure cost visibility, handles simulated provider failures, and demonstrates the trade-offs between cost optimization and scheduling latency.

The design intentionally favors understandable scheduling policies, transactional consistency, reproducibility, and operational simplicity within the assessment scope.