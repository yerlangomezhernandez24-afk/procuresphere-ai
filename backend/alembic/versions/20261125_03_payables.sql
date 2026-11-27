ALTER TABLE memberships DROP CONSTRAINT memberships_roles_check;
ALTER TABLE memberships ADD CONSTRAINT memberships_roles_check CHECK (
    cardinality(roles) BETWEEN 1 AND 9 AND array_position(roles,NULL) IS NULL AND
    roles <@ ARRAY['org_admin','requester','approver','budget_manager','procurement_officer','auditor',
                   'receiving_officer','payables_analyst','financial_approver']::text[]
);
ALTER TABLE purchase_orders ADD UNIQUE(org_id,id,supplier_id);
ALTER TABLE goods_receipt_lines ADD UNIQUE(org_id,receipt_id,order_id,position);
ALTER TABLE goods_receipt_lines ADD COLUMN ap_allocated numeric(12,3) NOT NULL DEFAULT 0 CHECK(ap_allocated BETWEEN 0 AND accepted);

CREATE TABLE ap_documents (
    org_id uuid NOT NULL REFERENCES organizations(id),
    id uuid NOT NULL,
    supplier_id uuid,
    kind text NOT NULL CHECK(kind IN ('INVOICE','ORDER','RECEIPT','QUOTATION','EXCEPTION','COMMERCIAL')),
    related_id uuid,
    supersedes_id uuid,
    original_name text NOT NULL,
    mime text NOT NULL CHECK(mime IN ('application/pdf','application/xml','application/json')),
    size integer NOT NULL CHECK(size BETWEEN 1 AND 2097152),
    sha256 char(64) NOT NULL CHECK(sha256 ~ '^[0-9a-f]{64}$'),
    content bytea NOT NULL,
    status text NOT NULL DEFAULT 'RECEIVED' CHECK(status IN ('RECEIVED','EXTRACTED','REVIEW_REQUIRED','VERIFIED','UNSUPPORTED','FAILED')),
    version integer NOT NULL DEFAULT 1 CHECK(version>0),
    actor_id uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,id,supplier_id),
    UNIQUE NULLS NOT DISTINCT(org_id,supplier_id,sha256),
    CHECK(size=octet_length(content)),
    CHECK(kind<>'INVOICE' OR supplier_id IS NOT NULL),
    FOREIGN KEY(org_id,supplier_id) REFERENCES suppliers(org_id,id),
    FOREIGN KEY(org_id,supersedes_id) REFERENCES ap_documents(org_id,id)
);
CREATE INDEX ap_documents_inbox ON ap_documents(org_id,created_at DESC,id);
CREATE INDEX ap_documents_supplier ON ap_documents(org_id,supplier_id,created_at DESC,id);

CREATE TABLE ap_extractions (
    org_id uuid NOT NULL,
    document_id uuid NOT NULL,
    document_version integer NOT NULL,
    actor_id uuid NOT NULL,
    status text NOT NULL CHECK(status IN ('EXTRACTED','REVIEW_REQUIRED','UNSUPPORTED','FAILED')),
    method text NOT NULL,
    result jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(org_id,document_id,document_version),
    FOREIGN KEY(org_id,document_id) REFERENCES ap_documents(org_id,id),
    FOREIGN KEY(org_id,actor_id) REFERENCES memberships(org_id,user_id)
);

CREATE TABLE ap_invoices (
    org_id uuid NOT NULL REFERENCES organizations(id),
    id uuid NOT NULL,
    supplier_id uuid NOT NULL,
    order_id uuid NOT NULL,
    document_id uuid,
    invoice_number text NOT NULL,
    normalized_number text NOT NULL,
    fiscal_key text,
    issued_on date NOT NULL,
    due_on date NOT NULL,
    currency varchar(3) NOT NULL CHECK(currency ~ '^[A-Z]{3}$'),
    subtotal numeric(19,2) NOT NULL CHECK(subtotal>=0),
    discount numeric(19,2) NOT NULL CHECK(discount>=0 AND discount<=subtotal),
    tax numeric(19,2) NOT NULL CHECK(tax>=0),
    total numeric(19,2) NOT NULL CHECK(total>0 AND total=subtotal-discount+tax),
    reported_total numeric(19,2) NOT NULL CHECK(reported_total>0),
    terms text NOT NULL,
    status text NOT NULL DEFAULT 'DRAFT' CHECK(status IN
      ('DRAFT','VALIDATED','EXCEPTION_REQUIRED','REVIEW_PENDING','SIMULATED_READY','REJECTED','RETURNED_FOR_CORRECTION')),
    version integer NOT NULL DEFAULT 1 CHECK(version>0),
    content_version integer NOT NULL DEFAULT 1 CHECK(content_version>0),
    created_by uuid NOT NULL,
    current_run_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,id,order_id),
    UNIQUE(org_id,supplier_id,normalized_number),
    UNIQUE(org_id,supplier_id,fiscal_key),
    UNIQUE(org_id,document_id),
    CHECK(due_on>=issued_on),
    FOREIGN KEY(org_id,order_id,supplier_id) REFERENCES purchase_orders(org_id,id,supplier_id),
    FOREIGN KEY(org_id,document_id,supplier_id) REFERENCES ap_documents(org_id,id,supplier_id),
    FOREIGN KEY(org_id,created_by) REFERENCES memberships(org_id,user_id)
);
CREATE INDEX ap_invoice_inbox ON ap_invoices(org_id,created_at DESC,id);
CREATE INDEX ap_invoice_status ON ap_invoices(org_id,status,due_on,id);
CREATE INDEX ap_invoice_signals ON ap_invoices(org_id,supplier_id,order_id,currency,total,issued_on);

CREATE TABLE ap_invoice_revisions (
    org_id uuid NOT NULL,
    invoice_id uuid NOT NULL,
    revision integer NOT NULL,
    actor_id uuid NOT NULL,
    source jsonb NOT NULL,
    reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(org_id,invoice_id,revision),
    FOREIGN KEY(org_id,invoice_id) REFERENCES ap_invoices(org_id,id),
    FOREIGN KEY(org_id,actor_id) REFERENCES memberships(org_id,user_id)
);
CREATE TABLE ap_invoice_lines (
    org_id uuid NOT NULL,
    invoice_id uuid NOT NULL,
    revision integer NOT NULL,
    position integer NOT NULL CHECK(position BETWEEN 1 AND 50),
    order_id uuid NOT NULL,
    order_position integer,
    item_code text NOT NULL,
    description text NOT NULL,
    unit text NOT NULL CHECK(unit IN ('EACH','SERVICE','KG','HOUR')),
    quantity numeric(12,3) NOT NULL CHECK(quantity>0),
    unit_cost numeric(14,2) NOT NULL CHECK(unit_cost>0),
    discount_rate numeric(5,2) NOT NULL CHECK(discount_rate BETWEEN 0 AND 100),
    tax_rate numeric(5,2) NOT NULL CHECK(tax_rate BETWEEN 0 AND 100),
    base numeric(19,2) NOT NULL,
    discount numeric(19,2) NOT NULL,
    extra numeric(19,2) NOT NULL CHECK(extra>=0),
    net numeric(19,2) NOT NULL CHECK(net=base-discount+extra),
    tax numeric(19,2) NOT NULL,
    total numeric(19,2) NOT NULL CHECK(total=net+tax AND total>0),
    PRIMARY KEY(org_id,invoice_id,revision,position),
    UNIQUE(org_id,invoice_id,revision,order_position),
    UNIQUE(org_id,invoice_id,revision,position,order_id,order_position),
    FOREIGN KEY(org_id,invoice_id,revision) REFERENCES ap_invoice_revisions(org_id,invoice_id,revision),
    FOREIGN KEY(org_id,invoice_id,order_id) REFERENCES ap_invoices(org_id,id,order_id),
    FOREIGN KEY(org_id,order_id,order_position) REFERENCES purchase_order_lines(org_id,order_id,position)
);

CREATE TABLE ap_policies (
    org_id uuid NOT NULL REFERENCES organizations(id),
    version integer NOT NULL,
    absolute numeric(19,2) NOT NULL CHECK(absolute>=0),
    percentage numeric(5,2) NOT NULL CHECK(percentage BETWEEN 0 AND 100),
    unit_price numeric(14,2) NOT NULL CHECK(unit_price>=0),
    rounding numeric(5,2) NOT NULL CHECK(rounding BETWEEN 0 AND 0.05),
    created_by uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(org_id,version),
    FOREIGN KEY(org_id,created_by) REFERENCES memberships(org_id,user_id)
);

CREATE TABLE ap_match_runs (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    invoice_id uuid NOT NULL,
    invoice_revision integer NOT NULL,
    order_version integer NOT NULL,
    policy_version integer NOT NULL,
    status text NOT NULL CHECK(status IN ('MATCHED','MATCHED_WITH_TOLERANCE','PARTIAL_MATCH','EXCEPTION_REQUIRED','BLOCKED')),
    result jsonb NOT NULL,
    actor_id uuid NOT NULL,
    correlation_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,id,invoice_id),
    FOREIGN KEY(org_id,invoice_id,invoice_revision) REFERENCES ap_invoice_revisions(org_id,invoice_id,revision),
    FOREIGN KEY(org_id,policy_version) REFERENCES ap_policies(org_id,version),
    FOREIGN KEY(org_id,actor_id) REFERENCES memberships(org_id,user_id)
);
ALTER TABLE ap_invoices ADD FOREIGN KEY(org_id,current_run_id,id) REFERENCES ap_match_runs(org_id,id,invoice_id);
CREATE INDEX ap_match_history ON ap_match_runs(org_id,invoice_id,created_at DESC,id);

CREATE TABLE ap_receipt_allocations (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    match_id uuid NOT NULL,
    invoice_id uuid NOT NULL,
    invoice_revision integer NOT NULL,
    invoice_position integer NOT NULL,
    order_id uuid NOT NULL,
    order_position integer NOT NULL,
    receipt_id uuid NOT NULL,
    quantity numeric(12,3) NOT NULL CHECK(quantity>0),
    released_at timestamptz,
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,match_id,invoice_position,receipt_id),
    FOREIGN KEY(org_id,match_id,invoice_id) REFERENCES ap_match_runs(org_id,id,invoice_id),
    FOREIGN KEY(org_id,invoice_id,invoice_revision,invoice_position,order_id,order_position)
      REFERENCES ap_invoice_lines(org_id,invoice_id,revision,position,order_id,order_position),
    FOREIGN KEY(org_id,receipt_id,order_id,order_position)
      REFERENCES goods_receipt_lines(org_id,receipt_id,order_id,position)
);
CREATE INDEX ap_active_allocations ON ap_receipt_allocations(org_id,order_id,receipt_id,order_position) WHERE released_at IS NULL;

CREATE TABLE ap_exceptions (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    invoice_id uuid NOT NULL,
    match_id uuid,
    code text NOT NULL,
    invoice_position integer NOT NULL DEFAULT 0,
    candidate_id uuid,
    severity text NOT NULL CHECK(severity IN ('HIGH','NORMAL','LOW')),
    state text NOT NULL DEFAULT 'OPEN' CHECK(state IN ('OPEN','ASSIGNED','UNDER_REVIEW','WAITING_FOR_INFORMATION','RESOLVED')),
    owner_id uuid,
    evidence jsonb NOT NULL,
    version integer NOT NULL DEFAULT 1 CHECK(version>0),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(org_id,id),
    UNIQUE NULLS NOT DISTINCT(org_id,invoice_id,code,invoice_position,candidate_id),
    FOREIGN KEY(org_id,invoice_id) REFERENCES ap_invoices(org_id,id),
    FOREIGN KEY(org_id,candidate_id) REFERENCES ap_invoices(org_id,id),
    FOREIGN KEY(org_id,match_id,invoice_id) REFERENCES ap_match_runs(org_id,id,invoice_id),
    FOREIGN KEY(org_id,owner_id) REFERENCES memberships(org_id,user_id)
);
CREATE INDEX ap_exceptions_queue ON ap_exceptions(org_id,state,updated_at DESC,id);

CREATE TABLE ap_financial_decisions (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    invoice_id uuid NOT NULL,
    match_id uuid NOT NULL,
    actor_id uuid NOT NULL,
    decision text NOT NULL CHECK(decision IN ('APPROVED_FOR_SIMULATION','REJECTED','RETURNED_FOR_CORRECTION')),
    reason text NOT NULL,
    correlation_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(org_id,id),
    UNIQUE(org_id,invoice_id,match_id),
    FOREIGN KEY(org_id,match_id,invoice_id) REFERENCES ap_match_runs(org_id,id,invoice_id),
    FOREIGN KEY(org_id,actor_id) REFERENCES memberships(org_id,user_id)
);
