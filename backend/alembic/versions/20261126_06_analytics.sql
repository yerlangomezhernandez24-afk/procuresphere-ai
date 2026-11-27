CREATE TABLE analytics_snapshots (
    org_id uuid NOT NULL REFERENCES organizations(id),
    id uuid NOT NULL,
    created_by uuid NOT NULL,
    created_at timestamptz NOT NULL,
    schema_version integer NOT NULL CHECK (schema_version>0),
    request_key varchar(64) NOT NULL,
    filters jsonb NOT NULL CHECK (jsonb_typeof(filters)='object'),
    payload jsonb NOT NULL CHECK (jsonb_typeof(payload)='object'),
    digest varchar(64) NOT NULL CHECK (digest ~ '^[0-9a-f]{64}$'),
    PRIMARY KEY (org_id,id),
    UNIQUE (org_id,created_by,request_key),
    FOREIGN KEY (org_id,created_by) REFERENCES memberships(org_id,user_id)
);
CREATE INDEX analytics_snapshots_recent ON analytics_snapshots(org_id,created_at DESC,id);
CREATE TABLE analytics_sla_policies (
    org_id uuid NOT NULL REFERENCES organizations(id),
    key text NOT NULL CHECK (key IN ('approval','rfq_response','receipt','exception','finance')),
    version integer NOT NULL CHECK (version > 0),
    target_minutes integer NOT NULL CHECK (target_minutes BETWEEN 1 AND 525600),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (org_id,key,version)
);
CREATE TABLE analytics_scenarios (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    snapshot_id uuid NOT NULL,
    created_by uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    request_key varchar(64) NOT NULL,
    parameters jsonb NOT NULL CHECK (jsonb_typeof(parameters)='object'),
    result jsonb NOT NULL CHECK (jsonb_typeof(result)='object'),
    PRIMARY KEY (org_id,id),
    UNIQUE (org_id,created_by,request_key),
    FOREIGN KEY (org_id,snapshot_id) REFERENCES analytics_snapshots(org_id,id),
    FOREIGN KEY (org_id,created_by) REFERENCES memberships(org_id,user_id)
);
CREATE INDEX analytics_scenarios_recent ON analytics_scenarios(org_id,snapshot_id,created_at DESC,id);
CREATE TABLE analytics_exports (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    snapshot_id uuid NOT NULL,
    created_by uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    request_key varchar(64) NOT NULL,
    request_digest varchar(64) NOT NULL CHECK (request_digest ~ '^[0-9a-f]{64}$'),
    kind text NOT NULL,
    format text NOT NULL CHECK (format IN ('csv','json')),
    content bytea NOT NULL CHECK (octet_length(content) BETWEEN 1 AND 4194304),
    digest varchar(64) NOT NULL CHECK (digest ~ '^[0-9a-f]{64}$'),
    PRIMARY KEY (org_id,id),
    UNIQUE (org_id,created_by,request_key),
    FOREIGN KEY (org_id,snapshot_id) REFERENCES analytics_snapshots(org_id,id),
    FOREIGN KEY (org_id,created_by) REFERENCES memberships(org_id,user_id)
);
CREATE INDEX analytics_exports_recent ON analytics_exports(org_id,created_at DESC,id);
GRANT SELECT, INSERT ON analytics_snapshots, analytics_sla_policies, analytics_scenarios, analytics_exports TO procure_app;
