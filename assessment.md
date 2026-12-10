
what i am thinking. Lets get it done by codex. And then we will discuss the tradeoff and what we have done. Because i am little fatigue right now.

Bilkul bro. Given the fatigue and the three-hour time cap, that's a sensible approach. AI usage is explicitly allowed, so we should leverage Codex effectively.

We've already discussed enough architectural decisions to guide the implementation.
Give Codex these inputs

Create a project directory and include:
shared-gpu-job-broker/
├── ASSESSMENT.md
└── data/
    └── 01a_trace.csv

Put the original assessment requirements in ASSESSMENT.md.

Then open the project in Codex and give it the following prompt.

Act as a senior full-stack engineer. Implement the Shared GPU Job Broker described in ASSESSMENT.md using the supplied synthetic trace in data/01a_trace.csv.

This is a time-boxed take-home assessment for an R&D Engineer 4 position. Prioritize correctness, simplicity, maintainability, and explainability over feature count. The candidate must understand and defend the implementation without AI during a subsequent 90-minute interview.
Technology stack

    Python 3.10+

    FastAPI

    SQLite

    React with TypeScript and Vite

    Pytest

    Minimal external dependencies

Use a modular monolith. Do not introduce Redis, Kafka, Celery, Kubernetes, or unnecessary infrastructure.
Architectural decisions

    Use an event-driven simulator with a simulated clock and a min-heap priority queue. Never use real sleeps.

    Persist jobs, nodes, pending events, simulated time, reservations, retry state, and billing history in SQLite.

    Use atomic database transactions for state transitions and event processing.

    Implement job submission idempotency using database-level uniqueness.

    Use best-fit scheduling for existing ready nodes.

    Use demand-aware provisioning where practical, considering queued jobs and the maximum 10-node limit.

    Reserve GPU capacity on provisioning nodes to prevent duplicate provisioning.

    Enforce team isolation during concurrent execution. Allow sequential node reuse after assumed simulated data cleanup.

    Handle provider capacity failures using bounded exponential backoff with jitter. Model burst failures and startup failures.

    Use round-robin scheduling between teams and priority aging within teams if time permits. Do not preempt running jobs.

    Implement a configurable idle timeout. Revalidate node state when processing idle termination events.

    Derive available GPU capacity from running jobs and reservations rather than maintaining redundant counters.

    Attribute startup costs to the provisioning team, running costs to the current team, and idle costs to the last owning team.

    Account for per-second billing and the 10-minute minimum.

    Treat GPU-hours and monetary cost as separate metrics.

    Exclude interruptible nodes from the initial implementation and document this decision.

    Use deterministic seeded simulation where possible. Ensure the scheduler never accesses actual job durations or outcomes before execution completes.

Frontend

Build a functional, clean dashboard containing:

    Summary cards for queued jobs, running jobs, active nodes, GPU utilization, and total cost.

    Job queue with team, GPU requirements, priority, status, and waiting time.

    Node inventory with capacity, occupied GPUs, reserved GPUs, team, and lifecycle status.

    Cost breakdown per team.

    Job submission and cancellation controls.

    Simulated clock controls.

    Loading, empty, and error states.

Keep the frontend simple and responsive. Prioritize working API integration over decorative complexity.
Trace replay

Inspect the actual CSV before making assumptions about its contents.

Identify invalid records, duplicates, timestamp ordering issues, and inaccurate duration estimates. Document the chosen handling policy.

Replay the trace through the same scheduling engine used by the HTTP API.

Report per-team wait-time percentiles, GPU-hours, total cost, rejected records, and unfinished jobs, if any.

If time permits, compare demand-aware provisioning against cheapest-suitable-node provisioning using comparable simulation conditions.
Testing priorities

    Duplicate job submission

    GPU capacity constraints

    Maximum node limit

    Duplicate provisioning prevention

    Team isolation

    Provider failures and retries

    Queued and running job cancellation

    Stale idle termination events

    Minimum billing

    Cost attribution

    Restart recovery

    Trace validation

Working instructions

Read ASSESSMENT.md and inspect the CSV first.

Create a short implementation plan, then proceed autonomously.

Prioritize requirements 1–4 and 7, a simple implementation of requirement 6, the full-stack dashboard, and trace replay.

Commit incrementally using small, honest Git commits. Do not squash history.

Run the application, tests, frontend build, and trace replay. Do not claim that something works unless verified.

Keep the code straightforward. Avoid unnecessary abstractions, excessive design patterns, and speculative production infrastructure.

Document assumptions, trade-offs, known limitations, unfinished requirements, API endpoints, setup instructions, test commands, trace results, and AI usage in README.md.

Do not invent test results, trace metrics, or working-time records. Leave actual working-time reporting to the candidate.

At completion, provide a concise implementation summary, test results, outstanding issues, and a file-by-file walkthrough for interview preparation.
Once Codex finishes

Hum poore codebase ko systematically review karenge.
Review session	Topics
1	Architecture and project structure
2	Database schema and transactions
3	Scheduler and provisioning algorithm
4	Event-driven simulation
5	Failure handling and restart safety
6	Cost calculation
7	Frontend architecture
8	Trace results and trade-offs
9	Mock 90-minute interview
10	Live coding modifications without AI

I cannot directly launch your local Codex session from this chat, so you'll need to run the prompt there.

Ek cheez dhyan rakhna: Codex ko unlimited time mat dena. Assessment ka remaining time track karna, including our discussion and AI-assisted implementation.

Abhi tum thoda rest kar lo. Implementation Codex se karwao. Baad mein hum ensure karenge ki code ki har important decision tum independently explain kar sako.
where is assessment.md?

Bro, ASSESSMENT.md is not an existing file. It's the original assessment instructions you pasted here, saved as a Markdown file so Codex can refer to them throughout implementation.

I'll create it for you.
Download both files

    ASSESSMENT.md — Complete original assessment instructions.
    01a_trace.csv — Original synthetic dataset.

Project structure

Place both files in your local project like this:
shared-gpu-job-broker/
├── ASSESSMENT.md
└── data/
    └── 01a_trace.csv

Then open shared-gpu-job-broker in Codex and paste the implementation prompt I provided earlier.

I've preserved the original assessment requirements without adding our architectural decisions. Those remain separate in the Codex prompt.
ASSESSMENT.mdDocument
01a_trace.csvSpreadsheet
Take-home exercise: Shared GPU Job Broker

For the R&D Engineer 4 (Full-stack) position
The scenario (fictional)

Northwind Labs is a fictional company. Its machine-learning (ML) teams run heavy computing jobs on rented cloud machines, and the company wants one shared service to place those jobs and keep the bill under control. This scenario is fictional. It does not describe any real company or system, and you will not be asked about any real company's platform.

There is no single right answer. We care how you think, what you choose to build first, and how clearly you explain it. No ML or GPU knowledge is needed for the core service. Where something is unclear, make an assumption and write it down. All data files are synthetic, generated for this exercise, and deliberately imperfect, like real data: decide how to handle any problems you find and say how.
Plain-language primer

    ML engineer: a software engineer who builds and runs programs that train or run AI models. Each such program, submitted to the shared service, is a job. A job can run from minutes to days.
    GPU: a special processor these jobs need. For this exercise treat it as a countable, expensive resource, like CPU cores or seats in a meeting room. A job asks for 1, 2, 4 or 8 of them. You do not need to know how they work.
    Node: a rented cloud machine that has 1, 4 or 8 GPUs. You pay for it per second from the moment you ask for it until you give it back, even when nothing is running on it. It takes several minutes to start.
    Analogy: a shared pool of build runners in a CI system. Jobs wait in a queue, runners cost money while they are up, and someone has to decide when to start and stop them and who pays.

Ground rules

    Time cap: 3 hours. Stop at 3 hours even if unfinished. Not everything fits, and that is intended: decide what matters and be ready to say why. Write down what you cut and what you would do next. What we expect in 3 hours: requirements 1-4 and 7 working, a simple version of 6, the Full-stack role track, and the trace replay run with a short analysis. Requirement 5 and the policy comparison in 8 are where extra time helps, but a clear explanation beats extra code. We score the quality of your decisions, not the amount of code.
    AI tools are allowed and welcome for this exercise (Claude, Copilot, ChatGPT, anything). Tell us which you used and for what. The interviews that follow are without AI: you will be asked to explain and change your code live, so you must understand all of it.
    Use only the fictional data in this document and the data files. Do not use any employer's code or data.
    Your submission stays yours. We use it only to assess you, we do not reuse it in any product, and we delete our copies after the hiring decision.
    Python preferred (3.10+). Any web framework. Use a simulated clock, not real sleeps: it must run in seconds.
    Deliver as a link to a public Git repository on GitHub, GitLab or Bitbucket (https link; make it public when you submit, and you may delete it or make it private again once we tell you our decision), or as a single file made with git bundle create submission.bundle --all if you prefer not to publish it. Please send no zip files with programs inside. Commit as you work, in small steps, with honest messages: please do not squash your history. We must be able to run it and its tests using only what is in the repository, in under 10 minutes. Never commit passwords, keys or tokens.
    You have a 2-day window; the work itself should take 1 to 3 hours. Note when you started and finished and roughly how many hours you actually worked, including time spent with AI tools. If you spend more, say so. We would rather know the truth than guess. Taking longer is not a mark against you; it just tells us how to read the result.

The problem

Build a service, the Job Broker, that accepts jobs from teams, places them on nodes, starts and stops nodes to control cost, and reports cost per team.
Facts about the cloud provider
Node type	GPUs	Price per hour
gpu-s	1	1.00
gpu-m	4	4.50
gpu-l	8	8.50

    A job asks for 1, 2, 4 or 8 GPUs and an estimated duration. A job runs on one node and may share it with other jobs if GPUs are free.
    Nodes are started with launch_node(type) and ended with terminate_node(node_id). You write a fake provider.
    A launch can fail with CapacityUnavailable (the provider has none to give). Such problems tend to come in bursts, not as isolated failures.
    A node takes 4 to 8 minutes to become ready after launch. About 3% of launches never become ready (the provider reports failure after 15 minutes). You are billed from the moment of launch.
    Billing is per second with a 10-minute minimum per node.
    The provider also offers interruptible versions of each node type at 35% of the price. They can be taken back with 2 minutes' notice, on average about 5% of node-hours. Using them is optional.
    Maximum 10 nodes alive at once.
    Jobs are simulated: nothing real executes. Completion is reported by a call to your service or by your simulated clock.

What the people around the service say (all fictional)

These are opinions, not requirements. They pull in different directions on purpose. Decide how much weight each deserves and explain your reasoning.

    ML engineers: "My job should start within 10 minutes. I don't care about your cost."
    Finance: "Last month's compute bill doubled and about a third of it was idle time. Who is accountable?"
    Security: "One team's data must never sit on a machine at the same time as another team's job."
    Platform team (a small team): "We cannot be paged for this every week."

Requirements

    Submit a job: team, GPUs needed, estimated duration, priority (low, normal, high). Returns a job id. Submitting the same client-supplied key twice must not create two jobs.
    Scheduling: queued jobs are placed on a node with enough free GPUs. If none exists, launch a node that fits. If the provider fails, the system keeps working.
    Idle reaper: a node with no running jobs for more than N minutes (configurable) is terminated.
    Job lifecycle: queued → running → succeeded | failed | cancelled. Jobs can be cancelled while queued or running.
    Fairness: be reasonable about fairness between teams. We have deliberately not defined this. Choose a policy and justify it.
    Cost report: GPU-hours and cost per team for a time window. Idle node time costs money too. Decide how to attribute it and say why.
    Restart safety: stop and restart the service without losing jobs, nodes or cost history.
    Replay the trace: 01a_trace.csv is a week of synthetic submissions for Northwind Labs (all times UTC unless stated). Replay it through your simulator and report wait-time percentiles per team and total cost. Compare your policy with one alternative you choose.

Interface: a small HTTP API (submit, get, cancel, list queue/nodes, cost report). Define it yourself and document it.
Clarifications

    Your scheduler knows only the estimate. actual_minutes in the trace is when your simulator ends the job. Replay failed and cancelled rows at their actual_minutes; they count for cost and wait time.
    GPU-hours means the GPUs a job requested multiplied by the hours it ran.
    What high priority means beyond ordering (for example, whether it can interrupt running jobs) is yours to define. Document it.
    If an interruptible node is taken back, decide what happens to its jobs and document it. "About 5% of node-hours" means roughly that share of interruptible node time is lost this way; model it as you see fit.
    After a restart, simulated time resumes where it stopped, and nodes in your fake provider are still alive and billing.

Your role track: Full-stack (about 45 minutes of your 3 hours; it is scored and we will test it)

Give the service a front end: a page showing the queue, nodes and cost. Angular preferred; any modern framework is accepted.
