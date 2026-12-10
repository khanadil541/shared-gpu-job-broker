CREATE TABLE IF NOT EXISTS state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    now INTEGER NOT NULL, seed INTEGER NOT NULL, idle INTEGER NOT NULL CHECK (idle > 0),
    policy TEXT NOT NULL, last_team TEXT, attempts INTEGER NOT NULL DEFAULT 0,
    outage_until INTEGER NOT NULL DEFAULT 0, burst INTEGER NOT NULL DEFAULT 0,
    retry_at INTEGER, consecutive_failures INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS nodes (
    id INTEGER PRIMARY KEY, capacity INTEGER NOT NULL, hourly_cents INTEGER NOT NULL,
    status TEXT NOT NULL, team TEXT NOT NULL, launched INTEGER NOT NULL,
    ended INTEGER, idle_since INTEGER
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY, team TEXT NOT NULL, client_key TEXT NOT NULL,
    gpus INTEGER NOT NULL, estimate INTEGER NOT NULL, priority TEXT NOT NULL,
    status TEXT NOT NULL, submitted INTEGER NOT NULL, started INTEGER, ended INTEGER,
    node_id INTEGER REFERENCES nodes(id), reserved_node INTEGER REFERENCES nodes(id),
    UNIQUE(team, client_key)
);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status);
CREATE TABLE IF NOT EXISTS execution (
    job_id INTEGER PRIMARY KEY REFERENCES jobs(id), duration INTEGER NOT NULL, outcome TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, at INTEGER NOT NULL, kind TEXT NOT NULL, target INTEGER
);
CREATE TABLE IF NOT EXISTS billing (
    id INTEGER PRIMARY KEY, node_id INTEGER NOT NULL REFERENCES nodes(id),
    team TEXT NOT NULL, phase TEXT NOT NULL, started INTEGER NOT NULL, ended INTEGER,
    minimum_seconds INTEGER NOT NULL DEFAULT 0
);
