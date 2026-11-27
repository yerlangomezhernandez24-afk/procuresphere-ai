CREATE TABLE automation_versions (
    org_id uuid NOT NULL,
    workflow_id uuid NOT NULL,
    revision integer NOT NULL,
    state text NOT NULL CHECK (state IN ('VALIDATED','PUBLISHED','RETIRED','DISABLED')),
    artifact jsonb NOT NULL,
    digest varchar(64) NOT NULL,
    runtime smallint NOT NULL CHECK (runtime > 0),
    event_type text CHECK (event_type = 'InvoiceValidated'),
    validated_by uuid NOT NULL REFERENCES users(id),
    validated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    published_by uuid REFERENCES users(id),
    published_at timestamptz,
    ended_at timestamptz,
    PRIMARY KEY(org_id, workflow_id, revision),
    FOREIGN KEY(org_id, workflow_id, revision) REFERENCES workflow_revisions(org_id, workflow_id, version),
    CHECK (state <> 'PUBLISHED' OR (published_at IS NOT NULL AND ended_at IS NULL))
);
CREATE UNIQUE INDEX automation_one_published ON automation_versions(org_id, workflow_id) WHERE state='PUBLISHED';
CREATE INDEX automation_trigger_version ON automation_versions(org_id, event_type, published_at) WHERE event_type IS NOT NULL;

CREATE TABLE automation_outbox (
    org_id uuid NOT NULL REFERENCES organizations(id),
    id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('InvoiceValidated','GoodsReceiptRecorded')),
    subject_id uuid NOT NULL,
    subject_version integer NOT NULL CHECK (subject_version > 0),
    actor_id uuid NOT NULL REFERENCES users(id),
    correlation_id uuid NOT NULL,
    causation_id uuid,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    handled_at timestamptz,
    available_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    attempts smallint NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 5),
    disposition text CHECK (disposition IN ('DELIVERED','EXHAUSTED')),
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,kind,subject_id,subject_version)
);
CREATE INDEX automation_outbox_due ON automation_outbox(available_at,id) WHERE handled_at IS NULL;
CREATE INDEX automation_outbox_history ON automation_outbox(org_id,occurred_at DESC,id DESC);

CREATE TABLE automation_executions (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    workflow_id uuid NOT NULL,
    revision integer NOT NULL,
    invoice_id uuid NOT NULL,
    initiator_id uuid NOT NULL REFERENCES users(id),
    correlation_id uuid NOT NULL,
    source_event uuid,
    request_key varchar(128),
    state text NOT NULL CHECK (state IN ('QUEUED','RUNNING','WAITING_FOR_HUMAN','WAITING_FOR_EVENT',
        'WAITING_FOR_TIMER','RETRY_SCHEDULED','COMPLETED','FAILED','CANCELLED')),
    node_id varchar(64) NOT NULL,
    invoice_revision integer NOT NULL CHECK (invoice_revision > 0),
    context jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    started_at timestamptz,
    finished_at timestamptz,
    deadline_at timestamptz NOT NULL DEFAULT (clock_timestamp() + interval '15 days'),
    due_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    wait_subject uuid,
    wait_version integer,
    lease_token uuid,
    lease_until timestamptz,
    wait_event uuid,
    PRIMARY KEY(org_id,id),
    FOREIGN KEY(org_id,workflow_id,revision) REFERENCES automation_versions(org_id,workflow_id,revision),
    FOREIGN KEY(org_id,invoice_id) REFERENCES ap_invoices(org_id,id),
    FOREIGN KEY(org_id,source_event) REFERENCES automation_outbox(org_id,id),
    FOREIGN KEY(org_id,wait_event) REFERENCES automation_outbox(org_id,id),
    UNIQUE(org_id,workflow_id,source_event),
    UNIQUE(org_id,initiator_id,request_key),
    CHECK ((lease_token IS NULL) = (lease_until IS NULL))
);
CREATE UNIQUE INDEX automation_one_active_invoice ON automation_executions(org_id,invoice_id)
    WHERE state NOT IN ('COMPLETED','FAILED','CANCELLED');
CREATE INDEX automation_queue ON automation_executions(due_at,id)
    WHERE state NOT IN ('COMPLETED','FAILED','CANCELLED');
CREATE INDEX automation_executions_tenant ON automation_executions(org_id,created_at DESC,id DESC);

CREATE TABLE automation_steps (
    org_id uuid NOT NULL,
    execution_id uuid NOT NULL,
    node_id varchar(64) NOT NULL,
    state text NOT NULL CHECK (state IN ('READY','RUNNING','SUCCEEDED','FAILED','WAITING','CANCELLED')),
    attempts smallint NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 3),
    effect jsonb,
    output jsonb,
    entered_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ended_at timestamptz,
    PRIMARY KEY(org_id,execution_id,node_id),
    FOREIGN KEY(org_id,execution_id) REFERENCES automation_executions(org_id,id)
);
CREATE TABLE automation_attempts (
    org_id uuid NOT NULL,
    execution_id uuid NOT NULL,
    node_id varchar(64) NOT NULL,
    number smallint NOT NULL CHECK (number BETWEEN 1 AND 3),
    id uuid NOT NULL,
    worker varchar(64) NOT NULL,
    state text NOT NULL CHECK (state IN ('RUNNING','SUCCEEDED','FAILED','ABANDONED','CANCELLED')),
    error varchar(80),
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ended_at timestamptz,
    PRIMARY KEY(org_id,execution_id,node_id,number),
    UNIQUE(org_id,id),
    FOREIGN KEY(org_id,execution_id,node_id) REFERENCES automation_steps(org_id,execution_id,node_id)
);
CREATE TABLE automation_tasks (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    execution_id uuid NOT NULL,
    node_id varchar(64) NOT NULL,
    state text NOT NULL CHECK (state IN ('OPEN','APPROVED','REJECTED','INFORMATION_REQUESTED','EXPIRED','CANCELLED')),
    priority text NOT NULL CHECK (priority IN ('NORMAL','HIGH')),
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    invoice_version integer NOT NULL,
    match_id uuid NOT NULL,
    due_at timestamptz NOT NULL,
    claimed_by uuid REFERENCES users(id),
    decided_by uuid REFERENCES users(id),
    request_key varchar(128),
    reason varchar(500),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    resolved_at timestamptz,
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,execution_id,node_id),
    FOREIGN KEY(org_id,execution_id,node_id) REFERENCES automation_steps(org_id,execution_id,node_id),
    FOREIGN KEY(org_id,match_id) REFERENCES ap_match_runs(org_id,id)
);
CREATE INDEX automation_task_inbox ON automation_tasks(org_id,state,due_at,id);
CREATE TABLE automation_activity (
    org_id uuid NOT NULL,
    id bigint GENERATED ALWAYS AS IDENTITY,
    execution_id uuid NOT NULL,
    correlation_id uuid NOT NULL,
    causation_id uuid,
    node_id varchar(64),
    attempt_id uuid,
    action varchar(80) NOT NULL,
    previous_state varchar(30),
    new_state varchar(30),
    actor_id uuid REFERENCES users(id),
    service varchar(64),
    metadata jsonb NOT NULL DEFAULT '{}',
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY(org_id,id),
    FOREIGN KEY(org_id,execution_id) REFERENCES automation_executions(org_id,id),
    CHECK (actor_id IS NOT NULL OR service IS NOT NULL)
);
CREATE INDEX automation_activity_execution ON automation_activity(org_id,execution_id,id);
CREATE TABLE automation_incidents (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    execution_id uuid NOT NULL,
    node_id varchar(64) NOT NULL,
    code varchar(80) NOT NULL,
    state text NOT NULL DEFAULT 'OPEN' CHECK (state IN ('OPEN','ACKNOWLEDGED')),
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    resolved_at timestamptz,
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,execution_id,node_id),
    FOREIGN KEY(org_id,execution_id,node_id) REFERENCES automation_steps(org_id,execution_id,node_id)
);
CREATE INDEX automation_incident_history ON automation_incidents(org_id,occurred_at DESC,id DESC);
CREATE TABLE automation_workers (
    worker varchar(64) PRIMARY KEY,
    heartbeat_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
