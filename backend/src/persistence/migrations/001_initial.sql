CREATE SCHEMA IF NOT EXISTS app;
CREATE TABLE IF NOT EXISTS app.schema_version (
    version integer PRIMARY KEY, installed_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS app.sessions (
    id uuid PRIMARY KEY,
    principal_id text NOT NULL,
    client_chat_id text NOT NULL,
    state text NOT NULL DEFAULT 'active' CHECK (state IN ('active','human_pending','closed')),
    input_seq bigint NOT NULL DEFAULT 0,
    event_seq bigint NOT NULL DEFAULT 0,
    lease_owner uuid,
    lease_until timestamptz,
    generation bigint NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (principal_id, client_chat_id)
);
CREATE TABLE IF NOT EXISTS app.messages (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES app.sessions(id),
    input_seq bigint NOT NULL,
    client_message_id text NOT NULL,
    payload_hash text NOT NULL,
    text text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (session_id, client_message_id),
    UNIQUE (session_id, input_seq)
);
CREATE TABLE IF NOT EXISTS app.runs (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES app.sessions(id),
    message_id uuid NOT NULL UNIQUE REFERENCES app.messages(id),
    input_seq bigint NOT NULL,
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','completed','failed')),
    attempt integer NOT NULL DEFAULT 0,
    available_at timestamptz NOT NULL DEFAULT now(),
    result jsonb,
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);
CREATE INDEX IF NOT EXISTS runs_session_queue ON app.runs(session_id, input_seq)
    WHERE status IN ('queued','running');
CREATE TABLE IF NOT EXISTS app.events (
    session_id uuid NOT NULL REFERENCES app.sessions(id),
    event_id bigint NOT NULL,
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (session_id, event_id)
);
CREATE TABLE IF NOT EXISTS app.handoffs (
    id uuid PRIMARY KEY,
    session_id uuid NOT NULL REFERENCES app.sessions(id),
    run_id uuid NOT NULL UNIQUE REFERENCES app.runs(id),
    reason text NOT NULL,
    payload jsonb NOT NULL,
    status text NOT NULL CHECK (
        status IN ('pending','sending','delivered','failed','unavailable','cancelled')
    ),
    attempt integer NOT NULL DEFAULT 0,
    available_at timestamptz NOT NULL DEFAULT now(),
    lease_owner uuid,
    lease_until timestamptz,
    ticket_id text,
    created_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO app.schema_version(version) VALUES (1) ON CONFLICT DO NOTHING;
