ALTER TABLE users ADD COLUMN principal_kind text NOT NULL DEFAULT 'internal'
    CHECK (principal_kind IN ('internal', 'supplier'));
ALTER TABLE users ADD UNIQUE (id, principal_kind);
ALTER TABLE memberships ADD COLUMN principal_kind text NOT NULL DEFAULT 'internal' CHECK (principal_kind='internal');
ALTER TABLE memberships ADD FOREIGN KEY (user_id,principal_kind) REFERENCES users(id,principal_kind);

CREATE TABLE suppliers (
    org_id uuid NOT NULL REFERENCES organizations(id),
    id uuid NOT NULL,
    code text NOT NULL,
    legal_name text NOT NULL,
    trade_name text NOT NULL,
    tax_id text NOT NULL,
    country varchar(2) NOT NULL,
    currency varchar(3) NOT NULL,
    profile jsonb NOT NULL,
    state text NOT NULL DEFAULT 'DRAFT' CHECK (state IN
        ('DRAFT','PENDING_REVIEW','ACTIVE','SUSPENDED','BLOCKED','ARCHIVED')),
    version integer NOT NULL DEFAULT 1 CHECK (version>0),
    created_by uuid NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,code),
    UNIQUE(org_id,country,tax_id),
    FOREIGN KEY(org_id,created_by) REFERENCES memberships(org_id,user_id)
);
CREATE INDEX suppliers_list ON suppliers(org_id,state,legal_name,id);

CREATE TABLE supplier_revisions (
    org_id uuid NOT NULL,
    supplier_id uuid NOT NULL,
    version integer NOT NULL,
    actor_id uuid NOT NULL,
    state text NOT NULL,
    reason text,
    snapshot jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(org_id,supplier_id,version),
    FOREIGN KEY(org_id,supplier_id) REFERENCES suppliers(org_id,id),
    FOREIGN KEY(org_id,actor_id) REFERENCES memberships(org_id,user_id)
);

CREATE TABLE supplier_memberships (
    org_id uuid NOT NULL,
    user_id uuid NOT NULL,
    supplier_id uuid NOT NULL,
    principal_kind text NOT NULL DEFAULT 'supplier' CHECK (principal_kind='supplier'),
    active boolean NOT NULL DEFAULT true,
    PRIMARY KEY(org_id,user_id),
    FOREIGN KEY(org_id,supplier_id) REFERENCES suppliers(org_id,id),
    FOREIGN KEY(user_id,principal_kind) REFERENCES users(id,principal_kind)
);
CREATE INDEX supplier_memberships_lookup ON supplier_memberships(user_id,org_id) WHERE active;
ALTER TABLE audit_events ALTER COLUMN actor_id DROP NOT NULL;
ALTER TABLE audit_events ADD COLUMN supplier_actor_id uuid;
ALTER TABLE audit_events ADD FOREIGN KEY (org_id,supplier_actor_id) REFERENCES supplier_memberships(org_id,user_id);
ALTER TABLE audit_events ADD CHECK (num_nonnulls(actor_id,supplier_actor_id)=1);
ALTER TABLE audit_events ADD COLUMN metadata jsonb NOT NULL DEFAULT '{}';

CREATE TABLE rfqs (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    req_id uuid NOT NULL,
    owner_id uuid NOT NULL,
    description text NOT NULL,
    category text NOT NULL,
    currency varchar(3) NOT NULL,
    deadline timestamptz NOT NULL,
    opened_at timestamptz,
    state text NOT NULL DEFAULT 'DRAFT' CHECK (state IN
        ('DRAFT','OPEN','CLOSED','EVALUATING','AWARDED','CANCELLED')),
    version integer NOT NULL DEFAULT 1 CHECK (version>0),
    publication_version integer,
    lines jsonb NOT NULL,
    weights jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,req_id),
    UNIQUE(org_id,id,req_id),
    FOREIGN KEY(org_id,req_id) REFERENCES requisitions(org_id,id),
    FOREIGN KEY(org_id,owner_id) REFERENCES memberships(org_id,user_id)
);
CREATE INDEX rfqs_list ON rfqs(org_id,state,deadline,id);

CREATE TABLE rfq_invitations (
    org_id uuid NOT NULL,
    rfq_id uuid NOT NULL,
    supplier_id uuid NOT NULL,
    PRIMARY KEY(org_id,rfq_id,supplier_id),
    FOREIGN KEY(org_id,rfq_id) REFERENCES rfqs(org_id,id),
    FOREIGN KEY(org_id,supplier_id) REFERENCES suppliers(org_id,id)
);
CREATE INDEX invitations_by_supplier ON rfq_invitations(org_id,supplier_id,rfq_id);

CREATE TABLE quote_revisions (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    rfq_id uuid NOT NULL,
    supplier_id uuid NOT NULL,
    revision integer NOT NULL CHECK (revision>0),
    version integer NOT NULL DEFAULT 1 CHECK (version>0),
    previous_id uuid,
    state text NOT NULL DEFAULT 'DRAFT' CHECK (state IN
        ('DRAFT','SUBMITTED','WITHDRAWN','SUPERSEDED','SELECTED','NOT_SELECTED')),
    currency varchar(3) NOT NULL,
    lines jsonb NOT NULL,
    total numeric(19,2) NOT NULL CHECK(total>0),
    lead_days integer NOT NULL CHECK(lead_days>0),
    valid_until date NOT NULL,
    terms text NOT NULL,
    comments text NOT NULL,
    submitted_at timestamptz,
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,rfq_id,supplier_id,id),
    UNIQUE(org_id,rfq_id,supplier_id,revision),
    FOREIGN KEY(org_id,rfq_id,supplier_id) REFERENCES rfq_invitations(org_id,rfq_id,supplier_id),
    FOREIGN KEY(org_id,rfq_id,supplier_id,previous_id) REFERENCES quote_revisions(org_id,rfq_id,supplier_id,id)
);
CREATE UNIQUE INDEX one_quote_draft ON quote_revisions(org_id,rfq_id,supplier_id) WHERE state='DRAFT';
CREATE UNIQUE INDEX one_live_quote ON quote_revisions(org_id,rfq_id,supplier_id) WHERE state='SUBMITTED';
CREATE INDEX quotations_by_supplier ON quote_revisions(org_id,supplier_id,rfq_id,revision DESC);

CREATE TABLE sourcing_awards (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    rfq_id uuid NOT NULL,
    supplier_id uuid NOT NULL,
    quote_id uuid NOT NULL,
    proposed_by uuid NOT NULL,
    confirmed_by uuid,
    justification text NOT NULL,
    evaluation jsonb NOT NULL,
    state text NOT NULL DEFAULT 'PROPOSED' CHECK(state IN ('PROPOSED','CONFIRMED','REJECTED')),
    created_at timestamptz NOT NULL DEFAULT now(),
    confirmed_at timestamptz,
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,id,rfq_id,supplier_id,quote_id),
    FOREIGN KEY(org_id,rfq_id,supplier_id,quote_id) REFERENCES quote_revisions(org_id,rfq_id,supplier_id,id),
    FOREIGN KEY(org_id,proposed_by) REFERENCES memberships(org_id,user_id),
    FOREIGN KEY(org_id,confirmed_by) REFERENCES memberships(org_id,user_id),
    CHECK (confirmed_by IS NULL OR proposed_by<>confirmed_by)
);
CREATE UNIQUE INDEX one_current_award ON sourcing_awards(org_id,rfq_id) WHERE state IN ('PROPOSED','CONFIRMED');

ALTER TABLE budget_reservations ADD UNIQUE (org_id,id,requisition_id,budget_id,cost_center_id,currency);
ALTER TABLE budgets ADD COLUMN committed numeric(19,2) NOT NULL DEFAULT 0 CHECK(committed>=0 AND committed<=reserved);

CREATE TABLE purchase_orders (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    number bigint GENERATED ALWAYS AS IDENTITY,
    award_id uuid NOT NULL,
    req_id uuid NOT NULL,
    rfq_id uuid NOT NULL,
    supplier_id uuid NOT NULL,
    quote_id uuid NOT NULL,
    reservation_id uuid NOT NULL,
    budget_id uuid NOT NULL,
    cost_center_id uuid NOT NULL,
    currency varchar(3) NOT NULL,
    total numeric(19,2) NOT NULL CHECK (total>0),
    terms text NOT NULL,
    expected_on date NOT NULL,
    issued_at timestamptz,
    prepared_by uuid NOT NULL,
    approved_by uuid,
    issued_by uuid,
    state text NOT NULL DEFAULT 'DRAFT' CHECK (state IN (
       'DRAFT','PENDING_APPROVAL','APPROVED','ISSUED','ACKNOWLEDGED','PARTIALLY_RECEIVED','FULLY_RECEIVED',
       'CANCELLED','CLOSED')),
    version integer NOT NULL DEFAULT 1 CHECK (version>0),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,award_id),
    UNIQUE(org_id,reservation_id),
    UNIQUE(org_id,number),
    UNIQUE(org_id,id,budget_id,currency),
    FOREIGN KEY(org_id,award_id,rfq_id,supplier_id,quote_id)
        REFERENCES sourcing_awards(org_id,id,rfq_id,supplier_id,quote_id),
    FOREIGN KEY(org_id,rfq_id,req_id) REFERENCES rfqs(org_id,id,req_id),
    FOREIGN KEY(org_id,reservation_id,req_id,budget_id,cost_center_id,currency)
        REFERENCES budget_reservations(org_id,id,requisition_id,budget_id,cost_center_id,currency),
    FOREIGN KEY(org_id,prepared_by) REFERENCES memberships(org_id,user_id),
    FOREIGN KEY(org_id,approved_by) REFERENCES memberships(org_id,user_id),
    FOREIGN KEY(org_id,issued_by) REFERENCES memberships(org_id,user_id),
    CHECK (approved_by IS NULL OR approved_by<>prepared_by),
    CHECK (issued_by IS NULL OR issued_by<>approved_by)
);
CREATE INDEX orders_dispatch ON purchase_orders(org_id,state,expected_on,id);
CREATE INDEX orders_by_supplier ON purchase_orders(org_id,supplier_id,updated_at DESC,id);

CREATE TABLE purchase_order_lines (
    org_id uuid NOT NULL,
    order_id uuid NOT NULL,
    position integer NOT NULL,
    description text NOT NULL,
    quantity numeric(12,3) NOT NULL CHECK(quantity>0),
    unit text NOT NULL,
    pricing jsonb NOT NULL,
    total numeric(19,2) NOT NULL CHECK(total>0),
    accepted numeric(12,3) NOT NULL DEFAULT 0 CHECK(accepted>=0),
    rejected numeric(15,3) NOT NULL DEFAULT 0 CHECK(rejected>=0),
    cancelled numeric(12,3) NOT NULL DEFAULT 0 CHECK(cancelled>=0),
    PRIMARY KEY(org_id,order_id,position),
    CHECK(accepted+cancelled<=quantity),
    FOREIGN KEY(org_id,order_id) REFERENCES purchase_orders(org_id,id)
);

CREATE TABLE goods_receipts (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    order_id uuid NOT NULL,
    received_by uuid NOT NULL,
    delivery_reference text NOT NULL,
    notes text NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,id,order_id),
    UNIQUE(org_id,order_id,delivery_reference),
    FOREIGN KEY(org_id,order_id) REFERENCES purchase_orders(org_id,id),
    FOREIGN KEY(org_id,received_by) REFERENCES memberships(org_id,user_id)
);
CREATE INDEX receipts_by_order ON goods_receipts(org_id,order_id,received_at,id);
CREATE TABLE goods_receipt_lines (
    org_id uuid NOT NULL,
    receipt_id uuid NOT NULL,
    order_id uuid NOT NULL,
    position integer NOT NULL,
    delivered numeric(12,3) NOT NULL CHECK(delivered>0),
    accepted numeric(12,3) NOT NULL CHECK(accepted>=0),
    rejected numeric(12,3) NOT NULL CHECK(rejected>=0),
    notes text NOT NULL,
    PRIMARY KEY(org_id,receipt_id,position),
    CHECK(accepted+rejected=delivered),
    FOREIGN KEY(org_id,receipt_id,order_id) REFERENCES goods_receipts(org_id,id,order_id),
    FOREIGN KEY(org_id,order_id,position) REFERENCES purchase_order_lines(org_id,order_id,position)
);

CREATE TABLE budget_commitments (
    org_id uuid NOT NULL,
    order_id uuid NOT NULL,
    budget_id uuid NOT NULL,
    currency varchar(3) NOT NULL,
    original numeric(19,2) NOT NULL CHECK(original>0),
    held numeric(19,2) NOT NULL CHECK(held>=0 AND held<=original),
    PRIMARY KEY(org_id,order_id),
    UNIQUE(org_id,order_id,budget_id),
    FOREIGN KEY(org_id,order_id,budget_id,currency) REFERENCES purchase_orders(org_id,id,budget_id,currency)
);
CREATE INDEX commitments_by_budget ON budget_commitments(org_id,budget_id);

CREATE TABLE budget_movements (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    order_id uuid NOT NULL,
    budget_id uuid NOT NULL,
    actor_id uuid NOT NULL,
    kind text NOT NULL CHECK(kind IN ('CONVERSION','CANCELLATION')),
    reserved_delta numeric(19,2) NOT NULL CHECK(reserved_delta<=0),
    committed_delta numeric(19,2) NOT NULL,
    reason text NOT NULL,
    correlation_id uuid NOT NULL,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,order_id,kind),
    FOREIGN KEY(org_id,order_id,budget_id) REFERENCES budget_commitments(org_id,order_id,budget_id),
    FOREIGN KEY(org_id,actor_id) REFERENCES memberships(org_id,user_id)
);
CREATE INDEX movements_by_budget ON budget_movements(org_id,budget_id,occurred_at,id);

CREATE TABLE procurement_idempotency (
    org_id uuid NOT NULL REFERENCES organizations(id),
    actor_id uuid NOT NULL REFERENCES users(id),
    operation text NOT NULL,
    resource_id uuid NOT NULL,
    key_hash text NOT NULL,
    fingerprint text NOT NULL,
    result jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(org_id,actor_id,operation,resource_id,key_hash)
);
