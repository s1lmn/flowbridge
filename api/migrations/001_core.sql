CREATE TABLE workspace (
  id text PRIMARY KEY CHECK (id = 'northline'), demo boolean NOT NULL CHECK(demo),
  created_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO workspace(id,demo) VALUES ('northline',true);
CREATE TABLE member (
  role text PRIMARY KEY CHECK (role IN ('admin','operator','viewer')),
  hash text NOT NULL, timezone text NOT NULL DEFAULT 'Europe/Moscow'
);
CREATE TABLE web_session (
  hash text PRIMARY KEY, role text NOT NULL REFERENCES member,
  csrf text NOT NULL, expires timestamptz NOT NULL
);
CREATE TABLE encrypted_secret_ref (
  id text PRIMARY KEY, ciphertext bytea NOT NULL
);
CREATE TABLE connection (
  id text PRIMARY KEY, label text NOT NULL, kind text NOT NULL,
  mode text NOT NULL, secret_ref text REFERENCES encrypted_secret_ref,
  status text NOT NULL DEFAULT 'untested', last_test timestamptz, enabled boolean NOT NULL DEFAULT true
);
CREATE TABLE workflow (
  source text PRIMARY KEY, title text NOT NULL, version integer NOT NULL DEFAULT 0,
  every_minutes integer, next_tick timestamptz
);
CREATE TABLE workflow_version (
  source text NOT NULL REFERENCES workflow, version integer NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  max_attempts integer NOT NULL CHECK(max_attempts BETWEEN 1 AND 8),
  every_minutes integer, sample jsonb NOT NULL, PRIMARY KEY(source, version)
);
CREATE TABLE step (
  source text, version integer, position integer,
  definition jsonb NOT NULL, PRIMARY KEY(source,version,position),
  FOREIGN KEY (source,version) REFERENCES workflow_version
);
CREATE TABLE incoming_event (
  id uuid PRIMARY KEY, workspace text NOT NULL DEFAULT 'northline' REFERENCES workspace,
  source text NOT NULL REFERENCES workflow, event_id text NOT NULL, digest text NOT NULL,
  raw_encrypted bytea, raw_schema jsonb NOT NULL, scenario text NOT NULL,
  received timestamptz NOT NULL DEFAULT now(), UNIQUE(workspace,source,event_id)
);
CREATE TABLE run (
  id uuid PRIMARY KEY REFERENCES incoming_event, source text NOT NULL, version integer NOT NULL,
  event_id text NOT NULL, state text NOT NULL, position integer NOT NULL DEFAULT 0,
  normalized jsonb, normalized_schema jsonb, reason text, created_at timestamptz NOT NULL DEFAULT now(),
  finished timestamptz, FOREIGN KEY (source,version) REFERENCES workflow_version
);
CREATE INDEX runs_window ON run(created_at DESC);
CREATE INDEX runs_state ON run(state,created_at DESC);
CREATE TABLE outbox (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  run_id uuid NOT NULL REFERENCES run, position integer NOT NULL,
  operation_key text NOT NULL, status text NOT NULL DEFAULT 'ready',
  next_at timestamptz NOT NULL DEFAULT now(), lease uuid, lease_until timestamptz,
  attempt integer NOT NULL DEFAULT 0, cycle_attempt integer NOT NULL DEFAULT 0,
  UNIQUE(run_id,position,operation_key), UNIQUE(run_id,position)
);
CREATE INDEX outbox_due ON outbox(next_at) WHERE status='ready';
CREATE INDEX outbox_lease ON outbox(lease_until) WHERE status IN ('sent','leased');
CREATE TABLE step_attempt (
  outbox_id bigint NOT NULL REFERENCES outbox, attempt integer NOT NULL, state text NOT NULL,
  started timestamptz NOT NULL DEFAULT clock_timestamp(), duration_ms integer,
  code integer, reason text, snapshot jsonb, PRIMARY KEY(outbox_id,attempt)
);
CREATE TABLE dead_letter (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, outbox_id bigint NOT NULL REFERENCES outbox,
  reason text NOT NULL, review boolean NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  closed timestamptz, outcome text
);
CREATE UNIQUE INDEX one_open_letter ON dead_letter(outbox_id) WHERE closed IS NULL;
CREATE TABLE audit_event (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now(),
  actor text NOT NULL, action text NOT NULL, subject text NOT NULL
);
CREATE INDEX audit_recent ON audit_event(created_at DESC);
-- Simulators acknowledge in a *separate* transaction, never as part of the outbox write.
CREATE SCHEMA northline;
CREATE TABLE northline.receipt (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  target text NOT NULL, operation_key text UNIQUE,
  business_key text NOT NULL, fingerprint text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX receipts_lookup ON northline.receipt(target,business_key);
