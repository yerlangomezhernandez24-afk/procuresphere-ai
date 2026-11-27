ALTER TABLE automation_executions DROP CONSTRAINT automation_executions_state_check;
ALTER TABLE automation_executions ADD CONSTRAINT automation_executions_state_check
    CHECK (state IN ('QUEUED','RUNNING','WAITING_FOR_HUMAN','WAITING_FOR_EVENT','WAITING_FOR_TIMER',
                     'WAITING_FOR_AI','RETRY_SCHEDULED','COMPLETED','FAILED','CANCELLED'));

CREATE TABLE ai_knowledge (
    org_id uuid NOT NULL REFERENCES organizations(id),
    id uuid NOT NULL,
    revision integer NOT NULL CHECK(revision>0),
    code varchar(48) NOT NULL,
    title varchar(120) NOT NULL,
    scope text NOT NULL CHECK(scope IN ('INTERNAL','COMPLIANCE')),
    valid_from date NOT NULL,
    valid_until date,
    withdrawn boolean NOT NULL DEFAULT false,
    original_document_id uuid,
    digest char(64) NOT NULL,
    rule_key varchar(48),
    rule_value varchar(120),
    actor_id uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY(org_id,id,revision),
    UNIQUE(org_id,code,revision),
    FOREIGN KEY(org_id,original_document_id) REFERENCES ap_documents(org_id,id),
    CHECK(valid_until IS NULL OR valid_until>=valid_from)
);
CREATE INDEX ai_policy_by_org ON ai_knowledge(org_id,code,revision DESC);
CREATE TABLE ai_passages (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    source_id uuid NOT NULL,
    source_revision integer NOT NULL,
    position smallint NOT NULL CHECK(position BETWEEN 1 AND 25),
    heading varchar(120) NOT NULL,
    body varchar(2000) NOT NULL,
    tokens tsvector GENERATED ALWAYS AS (to_tsvector('spanish',heading || ' ' || body)) STORED,
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,source_id,source_revision,position),
    FOREIGN KEY(org_id,source_id,source_revision) REFERENCES ai_knowledge(org_id,id,revision)
);
CREATE INDEX ai_passage_search ON ai_passages USING gin(tokens);

CREATE TABLE ai_document_reviews (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    document_id uuid NOT NULL,
    document_version integer NOT NULL,
    extraction_version integer NOT NULL,
    digest char(64) NOT NULL,
    actor_id uuid NOT NULL REFERENCES users(id),
    state text NOT NULL CHECK(state IN ('CONFIRMED','RETURNED')),
    overrides jsonb NOT NULL,
    reason varchar(500) NOT NULL,
    request_key varchar(64) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,document_id,document_version),
    UNIQUE(org_id,actor_id,request_key),
    FOREIGN KEY(org_id,document_id,extraction_version) REFERENCES ap_extractions(org_id,document_id,document_version)
);

CREATE TABLE ai_runs (
    org_id uuid NOT NULL REFERENCES organizations(id),
    id uuid NOT NULL,
    actor_id uuid NOT NULL REFERENCES users(id),
    correlation_id uuid NOT NULL,
    agent varchar(24) NOT NULL,
    agent_version smallint NOT NULL DEFAULT 1,
    resource_id uuid,
    intent varchar(24),
    question varchar(600) NOT NULL DEFAULT '',
    workflow_execution_id uuid,
    workflow_node varchar(64),
    request_key char(64),
    attempts smallint NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 2),
    lease uuid,
    lease_until timestamptz,
    state text NOT NULL CHECK(state IN ('QUEUED','RUNNING','WAITING_REVIEW','COMPLETED','FAILED',
        'TIMED_OUT','CANCELLED','ABSTAINED')),
    model varchar(80),
    model_digest char(64),
    latency_ms integer,
    error varchar(80),
    result jsonb,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    started_at timestamptz,
    finished_at timestamptz,
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,actor_id,request_key),
    UNIQUE(org_id,workflow_execution_id,workflow_node),
    FOREIGN KEY(org_id,workflow_execution_id) REFERENCES automation_executions(org_id,id),
    CHECK((lease IS NULL)=(lease_until IS NULL))
);
CREATE INDEX ai_run_queue ON ai_runs(state,created_at,id) WHERE state IN ('QUEUED','RUNNING');
CREATE INDEX ai_runs_by_org ON ai_runs(org_id,actor_id,created_at DESC,id DESC);
CREATE TABLE ai_run_events (
    org_id uuid NOT NULL,
    id bigint GENERATED ALWAYS AS IDENTITY,
    run_id uuid NOT NULL,
    action varchar(64) NOT NULL,
    actor_id uuid REFERENCES users(id),
    service varchar(64),
    detail jsonb NOT NULL DEFAULT '{}',
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY(org_id,id),
    FOREIGN KEY(org_id,run_id) REFERENCES ai_runs(org_id,id) ON DELETE CASCADE
);
CREATE INDEX ai_activity_by_run ON ai_run_events(org_id,run_id,id);

CREATE TABLE ai_proposals (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    run_id uuid NOT NULL,
    resource_id uuid NOT NULL,
    resource_version integer NOT NULL,
    digest char(64) NOT NULL,
    state text NOT NULL CHECK(state IN ('OPEN','APPROVED','REJECTED','CHANGES_REQUESTED','EXPIRED','STALE')),
    version integer NOT NULL DEFAULT 1,
    requester uuid NOT NULL REFERENCES users(id),
    reviewer uuid REFERENCES users(id),
    request_key char(64),
    reason varchar(500),
    expires_at timestamptz NOT NULL DEFAULT (clock_timestamp() + interval '24 hours'),
    decided_at timestamptz,
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,run_id),
    FOREIGN KEY(org_id,run_id) REFERENCES ai_runs(org_id,id) ON DELETE CASCADE,
    FOREIGN KEY(org_id,resource_id) REFERENCES ap_invoices(org_id,id)
);
CREATE INDEX ai_proposal_review ON ai_proposals(org_id,state,expires_at);

CREATE TABLE ai_runtime_probes (
    id smallint PRIMARY KEY CHECK (id=1),
    status varchar(40) NOT NULL,
    runtime_version varchar(40),
    model varchar(80) NOT NULL,
    digest char(64),
    latency_ms integer,
    context integer NOT NULL,
    gpu_bytes bigint,
    checked_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE ai_evaluations (
    org_id uuid NOT NULL REFERENCES organizations(id),
    id uuid NOT NULL,
    model varchar(80) NOT NULL,
    model_digest char(64) NOT NULL,
    agent varchar(24) NOT NULL,
    dataset_hash char(64) NOT NULL,
    verdict text NOT NULL CHECK(verdict IN ('NO_GO','GO_LIMITED')),
    metrics jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,model_digest,agent,dataset_hash)
);
CREATE TABLE ai_mcp_grants (
    org_id uuid NOT NULL REFERENCES organizations(id),
    id uuid NOT NULL,
    actor_id uuid NOT NULL REFERENCES users(id),
    session_hash char(64) NOT NULL,
    secret_hash char(64) NOT NULL UNIQUE,
    tool varchar(64) NOT NULL,
    scope jsonb NOT NULL,
    correlation_id uuid NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT (clock_timestamp()+interval '120 seconds'),
    revoked_at timestamptz,
    PRIMARY KEY(org_id,id)
);
CREATE INDEX ai_mcp_expiry ON ai_mcp_grants(expires_at);
