-- AgentSpace schema. Applied at every backend start, so every statement must be idempotent.
-- Hierarchy: host (office) -> department (a text column on agents) -> agent (employee).

CREATE TABLE IF NOT EXISTS hosts (
    id              SERIAL PRIMARY KEY,
    device_id       TEXT UNIQUE,                     -- fixed id of one MiniBot installation (its identity)
    name            TEXT NOT NULL,                   -- display name: MiniBot's BOT_HOST_NAME (default: hostname)
    info            JSONB NOT NULL DEFAULT '{}',     -- os, cpu_count, bot_version, ...
    cpu_percent     REAL,
    mem_percent     REAL,
    load1           REAL,
    report_interval INTEGER NOT NULL DEFAULT 30,     -- seconds between reports; used to tell "offline"
    first_seen_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Upgrade of databases created before device_id existed (hosts used to be identified by name).
ALTER TABLE hosts ADD COLUMN IF NOT EXISTS device_id TEXT;
CREATE UNIQUE INDEX IF NOT EXISTS hosts_device_id_key ON hosts (device_id);
ALTER TABLE hosts DROP CONSTRAINT IF EXISTS hosts_name_key;

CREATE TABLE IF NOT EXISTS agents (
    id                SERIAL PRIMARY KEY,
    host_id           INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
    kind              TEXT NOT NULL,                 -- docker | process | claude | ...
    agent_key         TEXT,                          -- identity inside one host and kind; the name when MiniBot sends no key
    name              TEXT NOT NULL,                 -- display name: container name / service or script name / session name
    department        TEXT NOT NULL DEFAULT '',      -- docker compose project / project folder
    status            TEXT NOT NULL,                 -- working | idle | error
    state             TEXT NOT NULL DEFAULT '',      -- raw text, e.g. "Up 5 days", "Exited (0) 2 hours ago"
    detail            JSONB NOT NULL DEFAULT '{}',   -- image, ports, pid, command, model, ...
    first_seen_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    status_changed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Upgrade of databases created before agent_key existed (agents used to be identified by name).
-- A Claude session is identified by its session id, so renaming it keeps the same row and its events.
ALTER TABLE agents ADD COLUMN IF NOT EXISTS agent_key TEXT;
UPDATE agents SET agent_key = name WHERE agent_key IS NULL;
ALTER TABLE agents ALTER COLUMN agent_key SET NOT NULL;
ALTER TABLE agents DROP CONSTRAINT IF EXISTS agents_host_id_kind_name_key;
CREATE UNIQUE INDEX IF NOT EXISTS agents_host_kind_key ON agents (host_id, kind, agent_key);

-- One row each time an agent's status changes (history for the future front end).
CREATE TABLE IF NOT EXISTS agent_events (
    id         BIGSERIAL PRIMARY KEY,
    agent_id   INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    old_status TEXT,
    new_status TEXT NOT NULL,
    at         TIMESTAMPTZ NOT NULL DEFAULT now()
);
-- The "missing" status no longer exists: agents that are not reported any more are deleted.
DELETE FROM agents WHERE status = 'missing';

CREATE INDEX IF NOT EXISTS agent_events_agent_at ON agent_events (agent_id, at DESC);

-- Report interval chosen on the dashboard for this device. NULL = never chosen: MiniBot keeps its own setting.
-- MiniBot gets it in the answer to its next report (the backend cannot reach a MiniBot by itself).
ALTER TABLE hosts ADD COLUMN IF NOT EXISTS desired_interval INTEGER;

-- CPU and memory of the last hour, one row per report, for the trend chart of each device.
-- Rows older than one hour are deleted at every report, so the number of rows follows the report
-- interval: 180 per device at 20 seconds, 60 at 60 seconds, 720 at 5 seconds.
CREATE TABLE IF NOT EXISTS host_metrics (
    host_id     INTEGER NOT NULL REFERENCES hosts(id) ON DELETE CASCADE,
    at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    cpu_percent REAL,
    mem_percent REAL,
    load1       REAL,
    PRIMARY KEY (host_id, at)
);
CREATE INDEX IF NOT EXISTS host_metrics_at ON host_metrics (at);
