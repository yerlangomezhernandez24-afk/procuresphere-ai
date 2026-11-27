CREATE TABLE organizations (
    id uuid PRIMARY KEY,
    slug text NOT NULL UNIQUE,
    name text NOT NULL
);

CREATE TABLE users (
    id uuid PRIMARY KEY,
    email text NOT NULL UNIQUE CHECK (email = lower(email)),
    name text NOT NULL,
    password_hash text NOT NULL,
    active boolean NOT NULL DEFAULT true
);

CREATE TABLE departments (
    org_id uuid NOT NULL REFERENCES organizations(id),
    id uuid NOT NULL,
    name text NOT NULL,
    PRIMARY KEY (org_id, id),
    UNIQUE (org_id, name)
);

CREATE TABLE cost_centers (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    department_id uuid NOT NULL,
    code text NOT NULL,
    name text NOT NULL,
    PRIMARY KEY (org_id, id),
    UNIQUE (org_id, department_id, id),
    UNIQUE (org_id, code),
    FOREIGN KEY (org_id, department_id) REFERENCES departments(org_id, id)
);

CREATE TABLE memberships (
    org_id uuid NOT NULL REFERENCES organizations(id),
    user_id uuid NOT NULL REFERENCES users(id),
    roles text[] NOT NULL CHECK (
        cardinality(roles) BETWEEN 1 AND 6 AND
        roles <@ ARRAY['org_admin','requester','approver','budget_manager','procurement_officer','auditor']::text[]
        AND array_position(roles, NULL) IS NULL
    ),
    department_id uuid,
    active boolean NOT NULL DEFAULT true,
    PRIMARY KEY (org_id, user_id),
    FOREIGN KEY (org_id, department_id) REFERENCES departments(org_id, id)
);
CREATE INDEX memberships_user ON memberships(user_id, org_id) WHERE active;

CREATE TABLE auth_sessions (
    token_hash text PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(id),
    expires_at timestamptz NOT NULL
);
CREATE INDEX auth_sessions_expiry ON auth_sessions(expires_at);

CREATE TABLE login_attempts (
    bucket text PRIMARY KEY,
    window_started timestamptz NOT NULL,
    attempts integer NOT NULL CHECK (attempts >= 0)
);

CREATE TABLE budgets (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    cost_center_id uuid NOT NULL,
    currency varchar(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    starts_on date NOT NULL,
    ends_on date NOT NULL CHECK (ends_on >= starts_on),
    allocated numeric(19,2) NOT NULL CHECK (allocated > 0),
    reserved numeric(19,2) NOT NULL DEFAULT 0 CHECK (reserved >= 0 AND reserved <= allocated),
    active boolean NOT NULL DEFAULT true,
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    PRIMARY KEY (org_id, id),
    UNIQUE (org_id, id, cost_center_id, currency),
    FOREIGN KEY (org_id, cost_center_id) REFERENCES cost_centers(org_id, id)
);
CREATE INDEX budget_lookup ON budgets(org_id, cost_center_id, currency, starts_on, ends_on);

CREATE TABLE requisitions (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    number bigint GENERATED ALWAYS AS IDENTITY,
    requester_id uuid NOT NULL,
    department_id uuid NOT NULL,
    cost_center_id uuid NOT NULL,
    justification text NOT NULL CHECK (length(justification) BETWEEN 1 AND 2000),
    priority text NOT NULL CHECK (priority IN ('LOW','NORMAL','HIGH','URGENT')),
    needed_on date NOT NULL,
    currency varchar(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    total numeric(19,2) NOT NULL CHECK (total > 0),
    status text NOT NULL DEFAULT 'DRAFT'
        CHECK (status IN ('DRAFT','SUBMITTED','UNDER_REVIEW','APPROVED','REJECTED','CANCELLED')),
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id),
    UNIQUE (org_id, number),
    UNIQUE (org_id, id, cost_center_id, currency),
    FOREIGN KEY (org_id, requester_id) REFERENCES memberships(org_id, user_id),
    FOREIGN KEY (org_id, department_id, cost_center_id)
        REFERENCES cost_centers(org_id, department_id, id)
);
CREATE INDEX requisitions_queue ON requisitions(org_id, status, updated_at DESC, id);
CREATE INDEX requisitions_owner ON requisitions(org_id, requester_id, updated_at DESC, id);

CREATE TABLE requisition_lines (
    org_id uuid NOT NULL,
    requisition_id uuid NOT NULL,
    position smallint NOT NULL CHECK (position BETWEEN 1 AND 50),
    description text NOT NULL CHECK (length(description) BETWEEN 1 AND 250),
    quantity numeric(12,3) NOT NULL CHECK (quantity > 0),
    unit_cost numeric(14,2) NOT NULL CHECK (unit_cost > 0),
    total numeric(19,2) GENERATED ALWAYS AS (round(quantity * unit_cost, 2)) STORED,
    PRIMARY KEY (org_id, requisition_id, position),
    FOREIGN KEY (org_id, requisition_id) REFERENCES requisitions(org_id, id)
);

CREATE TABLE approval_decisions (
    org_id uuid NOT NULL,
    requisition_id uuid NOT NULL,
    actor_id uuid NOT NULL,
    decision text NOT NULL CHECK (decision IN ('APPROVED','REJECTED')),
    reason text CHECK (length(reason) BETWEEN 1 AND 1000),
    previous_status text NOT NULL CHECK (previous_status = 'UNDER_REVIEW'),
    occurred_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, requisition_id),
    CHECK (decision <> 'REJECTED' OR reason IS NOT NULL),
    FOREIGN KEY (org_id, requisition_id) REFERENCES requisitions(org_id, id),
    FOREIGN KEY (org_id, actor_id) REFERENCES memberships(org_id, user_id)
);

CREATE TABLE budget_reservations (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    requisition_id uuid NOT NULL,
    budget_id uuid NOT NULL,
    cost_center_id uuid NOT NULL,
    currency varchar(3) NOT NULL,
    amount numeric(19,2) NOT NULL CHECK (amount > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id),
    UNIQUE (org_id, requisition_id),
    FOREIGN KEY (org_id, requisition_id, cost_center_id, currency)
        REFERENCES requisitions(org_id, id, cost_center_id, currency),
    FOREIGN KEY (org_id, budget_id, cost_center_id, currency)
        REFERENCES budgets(org_id, id, cost_center_id, currency)
);
CREATE INDEX reservations_budget ON budget_reservations(org_id, budget_id);

CREATE TABLE idempotency_records (
    org_id uuid NOT NULL,
    requisition_id uuid NOT NULL,
    operation text NOT NULL CHECK (operation = 'approve'),
    key_hash text NOT NULL,
    fingerprint text NOT NULL,
    actor_id uuid NOT NULL,
    result jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, requisition_id, operation, key_hash),
    FOREIGN KEY (org_id, requisition_id) REFERENCES requisitions(org_id, id),
    FOREIGN KEY (org_id, actor_id) REFERENCES memberships(org_id, user_id)
);

CREATE TABLE audit_events (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    actor_id uuid NOT NULL,
    action text NOT NULL,
    resource text NOT NULL,
    resource_id uuid NOT NULL,
    correlation_id uuid NOT NULL,
    previous_state text,
    new_state text,
    outcome text NOT NULL DEFAULT 'success' CHECK (outcome = 'success'),
    occurred_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, id),
    FOREIGN KEY (org_id, actor_id) REFERENCES memberships(org_id, user_id)
);
CREATE INDEX audit_recent ON audit_events(org_id, occurred_at DESC, id);

CREATE TABLE workflows (
    org_id uuid NOT NULL REFERENCES organizations(id),
    id uuid NOT NULL,
    head_version integer NOT NULL CHECK (head_version >= 1),
    is_example boolean NOT NULL,
    PRIMARY KEY (org_id, id)
);
CREATE TABLE workflow_revisions (
    org_id uuid NOT NULL,
    workflow_id uuid NOT NULL,
    version integer NOT NULL CHECK (version >= 1),
    name text NOT NULL,
    description text NOT NULL,
    status text NOT NULL CHECK (status IN ('draft','ready')),
    graph_json jsonb NOT NULL,
    saved_at timestamptz NOT NULL,
    PRIMARY KEY (org_id, workflow_id, version),
    FOREIGN KEY (org_id, workflow_id) REFERENCES workflows(org_id, id)
);
ALTER TABLE workflows ADD CONSTRAINT workflows_head_fk
    FOREIGN KEY (org_id, id, head_version)
    REFERENCES workflow_revisions(org_id, workflow_id, version) DEFERRABLE INITIALLY DEFERRED;
CREATE INDEX workflow_revisions_recent ON workflow_revisions(org_id, saved_at DESC, workflow_id);

CREATE TABLE legacy_imports (
    org_id uuid NOT NULL REFERENCES organizations(id),
    digest text NOT NULL,
    workflow_count integer NOT NULL,
    revision_count integer NOT NULL,
    imported_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, digest)
);

