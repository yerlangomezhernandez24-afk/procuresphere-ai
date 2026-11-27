CREATE TABLE integration_connectors (
    org_id uuid NOT NULL REFERENCES organizations(id),
    id uuid NOT NULL,
    name text NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    created_by uuid NOT NULL,
    state text NOT NULL DEFAULT 'DRAFT' CHECK (state IN ('DRAFT','ACTIVE','PAUSED','ARCHIVED')),
    revision integer NOT NULL DEFAULT 1,
    credential_version integer NOT NULL DEFAULT 1 CHECK (credential_version>0),
    revoked boolean NOT NULL DEFAULT false,
    subscribed text[] NOT NULL,
    allow_receipts boolean NOT NULL DEFAULT false,
    max_attempts integer NOT NULL CHECK (max_attempts BETWEEN 1 AND 8),
    mapping_version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    last_test_at timestamptz,
    last_test_result text,
    cooldown_until timestamptz,
    PRIMARY KEY (org_id,id),
    UNIQUE (org_id,name),
    FOREIGN KEY (org_id,created_by) REFERENCES memberships(org_id,user_id)
)
-- statement
CREATE TABLE integration_mappings (
    org_id uuid NOT NULL,
    connector_id uuid NOT NULL,
    version integer NOT NULL CHECK (version>0),
    fields jsonb NOT NULL,
    created_by uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (org_id,connector_id,version),
    FOREIGN KEY (org_id,connector_id) REFERENCES integration_connectors(org_id,id),
    FOREIGN KEY (org_id,created_by) REFERENCES memberships(org_id,user_id)
)
-- statement
CREATE TABLE integration_events (
    org_id uuid NOT NULL REFERENCES organizations(id),
    id uuid NOT NULL,
    event_type text NOT NULL,
    resource_type text NOT NULL,
    resource_id uuid NOT NULL,
    correlation_id uuid NOT NULL,
    causation_id uuid,
    source text NOT NULL,
    source_id text NOT NULL,
    occurred_at timestamptz NOT NULL,
    contract_version integer NOT NULL DEFAULT 1,
    payload jsonb NOT NULL,
    PRIMARY KEY (org_id,id),
    UNIQUE (org_id,source,source_id)
)
-- statement
CREATE INDEX integration_events_timeline ON integration_events(org_id,correlation_id,occurred_at,id)
-- statement
CREATE TABLE integration_outbox (
    org_id uuid NOT NULL,
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    connector_id uuid NOT NULL,
    event_id uuid NOT NULL,
    mapping_version integer NOT NULL,
    max_attempts integer NOT NULL CHECK (max_attempts BETWEEN 1 AND 8),
    state text NOT NULL DEFAULT 'PENDING' CHECK (state IN ('PENDING','LEASED','RETRY','DELIVERED','DEAD','ACKNOWLEDGED')),
    attempt integer NOT NULL DEFAULT 0 CHECK (attempt>=0),
    round_start integer NOT NULL DEFAULT 0 CHECK (round_start>=0),
    available_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    finished_at timestamptz,
    lease_token uuid,
    lease_until timestamptz,
    prepared bytea CHECK (octet_length(prepared)<=65536),
    result jsonb,
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,connector_id,event_id),
    FOREIGN KEY(org_id,event_id) REFERENCES integration_events(org_id,id),
    FOREIGN KEY(org_id,connector_id,mapping_version) REFERENCES integration_mappings(org_id,connector_id,version),
    CHECK ((state='LEASED')=(lease_token IS NOT NULL AND lease_until IS NOT NULL))
)
-- statement
CREATE INDEX integration_outbox_ready ON integration_outbox(available_at,id) WHERE state IN ('PENDING','RETRY','LEASED')
-- statement
CREATE INDEX integration_outbox_tenant_recent ON integration_outbox(org_id,created_at DESC,id)
-- statement
CREATE TABLE integration_attempts (
    org_id uuid NOT NULL,
    outbox_id uuid NOT NULL,
    number integer NOT NULL CHECK (number>0),
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ended_at timestamptz,
    outcome text NOT NULL DEFAULT 'STARTED',
    http_status integer,
    duration_ms integer,
    PRIMARY KEY(org_id,outbox_id,number),
    FOREIGN KEY(org_id,outbox_id) REFERENCES integration_outbox(org_id,id)
)
-- statement
CREATE TABLE integration_inbox (
    org_id uuid NOT NULL,
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    connector_id uuid NOT NULL,
    external_id uuid NOT NULL,
    order_id uuid NOT NULL,
    correlation_id uuid NOT NULL,
    contract_version integer NOT NULL,
    content_sha256 varchar(64) NOT NULL,
    payload jsonb NOT NULL,
    source text NOT NULL DEFAULT 'WEBHOOK' CHECK (source IN ('WEBHOOK','FILE_JSON')),
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    state text NOT NULL DEFAULT 'IN_REVIEW' CHECK (state IN ('IN_REVIEW','APPLIED','REJECTED')),
    result jsonb,
    reviewed_by uuid,
    reviewed_at timestamptz,
    PRIMARY KEY (org_id,id),
    UNIQUE (org_id,connector_id,external_id),
    FOREIGN KEY (org_id,connector_id) REFERENCES integration_connectors(org_id,id),
    FOREIGN KEY (org_id,order_id) REFERENCES purchase_orders(org_id,id),
    FOREIGN KEY (org_id,reviewed_by) REFERENCES memberships(org_id,user_id)
)
-- statement
CREATE INDEX integration_inbox_recent ON integration_inbox(org_id,received_at DESC,id)
-- statement
CREATE FUNCTION integration_route_event() RETURNS trigger LANGUAGE plpgsql SET search_path=public,pg_temp AS $$
BEGIN
    INSERT INTO integration_outbox(org_id,connector_id,event_id,mapping_version,max_attempts)
    SELECT NEW.org_id,c.id,NEW.id,c.mapping_version,c.max_attempts
    FROM integration_connectors c
    WHERE c.org_id=NEW.org_id AND c.state IN ('ACTIVE','PAUSED') AND NEW.event_type=ANY(c.subscribed);
    RETURN NEW;
END
$$
-- statement
CREATE TRIGGER integration_event_route AFTER INSERT ON integration_events
    FOR EACH ROW EXECUTE FUNCTION integration_route_event()
-- statement
CREATE FUNCTION integration_audit_event() RETURNS trigger LANGUAGE plpgsql SET search_path=public,pg_temp AS $$
DECLARE
    kind text;
    data jsonb;
BEGIN
    kind := CASE NEW.action
        WHEN 'requisition.approve' THEN 'purchase.request.approved'
        WHEN 'rfq.publish' THEN 'procurement.rfq.published'
        WHEN 'award.confirm' THEN 'procurement.award.confirmed'
        WHEN 'order.issue' THEN 'purchase.order.issued'
        WHEN 'order.cancel' THEN 'purchase.order.cancelled'
        WHEN 'receipt.created' THEN 'procurement.receipt.recorded'
        WHEN 'ap.invoice.create' THEN 'finance.invoice.received'
        WHEN 'ap.invoice.match' THEN 'finance.reconciliation.completed'
        WHEN 'ap.exception.detect' THEN 'finance.exception.opened'
        WHEN 'ap.exception.resolve' THEN 'finance.exception.resolved'
        WHEN 'ap.exception.reconciled' THEN 'finance.exception.resolved'
        WHEN 'ap.invoice.decision' THEN 'finance.decision.recorded'
    END;
    IF kind IS NULL THEN RETURN NEW; END IF;
    IF kind='purchase.order.issued' THEN
        SELECT jsonb_build_object('id',o.id,'number',o.number,'currency',o.currency,
                                  'total',o.total::text,'expected_on',o.expected_on,'supplier_id',o.supplier_id,
                                  'lines',(SELECT jsonb_agg(jsonb_build_object('position',l.position,'quantity',l.quantity::text,
                                                                            'unit',l.unit,'total',l.total::text) ORDER BY l.position)
                                           FROM purchase_order_lines l WHERE l.org_id=o.org_id AND l.order_id=o.id))
        INTO STRICT data FROM purchase_orders o WHERE o.org_id=NEW.org_id AND o.id=NEW.resource_id;
    ELSE
        data := jsonb_strip_nulls(jsonb_build_object('state',NEW.new_state,
                  'receipt_id',CASE WHEN NEW.action='receipt.created' THEN NEW.metadata->>'receipt_id' END));
    END IF;
    INSERT INTO integration_events(org_id,id,event_type,resource_type,resource_id,correlation_id,source,source_id,occurred_at,payload)
    VALUES(NEW.org_id,NEW.id,kind,NEW.resource,NEW.resource_id,NEW.correlation_id,'audit_events',NEW.id::text,NEW.occurred_at,data);
    RETURN NEW;
END
$$
-- statement
CREATE TRIGGER integration_audit_capture AFTER INSERT ON audit_events
    FOR EACH ROW WHEN (NEW.action IN ('requisition.approve','rfq.publish','award.confirm','order.issue','order.cancel',
      'receipt.created','ap.invoice.create','ap.invoice.match','ap.exception.detect','ap.exception.resolve',
      'ap.exception.reconciled','ap.invoice.decision')) EXECUTE FUNCTION integration_audit_event()
-- statement
CREATE FUNCTION integration_workflow_event() RETURNS trigger LANGUAGE plpgsql SET search_path=public,pg_temp AS $$
BEGIN
    INSERT INTO integration_events(org_id,id,event_type,resource_type,resource_id,correlation_id,causation_id,source,source_id,occurred_at,payload)
    VALUES(NEW.org_id,gen_random_uuid(),'workflow.execution.completed','automation_execution',NEW.execution_id,
           NEW.correlation_id,NEW.causation_id,'automation_activity',NEW.id::text,NEW.occurred_at,
           jsonb_build_object('state',NEW.new_state));
    RETURN NEW;
END
$$
-- statement
CREATE TRIGGER integration_workflow_capture AFTER INSERT ON automation_activity
    FOR EACH ROW WHEN (NEW.action='execution.completed') EXECUTE FUNCTION integration_workflow_event()
-- statement
GRANT SELECT,INSERT ON integration_connectors,integration_mappings,integration_events,integration_outbox,
    integration_attempts,integration_inbox TO procure_app
-- statement
GRANT UPDATE (state,revision,credential_version,revoked,mapping_version,last_test_at,last_test_result,cooldown_until)
    ON integration_connectors TO procure_app
-- statement
GRANT UPDATE (state,attempt,round_start,available_at,finished_at,lease_token,lease_until,prepared,result)
    ON integration_outbox TO procure_app
-- statement
GRANT UPDATE (ended_at,outcome,http_status,duration_ms) ON integration_attempts TO procure_app
-- statement
GRANT UPDATE (state,result,reviewed_by,reviewed_at) ON integration_inbox TO procure_app
