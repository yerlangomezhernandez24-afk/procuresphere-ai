ALTER TABLE integration_outbox ADD COLUMN original_id uuid;
ALTER TABLE integration_outbox DROP CONSTRAINT integration_outbox_org_id_connector_id_event_id_key;
ALTER TABLE integration_outbox ADD CONSTRAINT integration_outbox_original
    FOREIGN KEY(org_id,original_id) REFERENCES integration_outbox(org_id,id);
ALTER TABLE integration_outbox ADD CONSTRAINT integration_outbox_correction_once UNIQUE(org_id,original_id);
CREATE UNIQUE INDEX integration_outbox_first_event ON integration_outbox(org_id,connector_id,event_id) WHERE original_id IS NULL;
CREATE TABLE integration_corrections (
    org_id uuid NOT NULL,
    id uuid NOT NULL,
    original_id uuid NOT NULL,
    connector_id uuid NOT NULL,
    mapping_version integer NOT NULL,
    payload bytea NOT NULL CHECK(octet_length(payload) BETWEEN 1 AND 65536),
    content_sha256 varchar(64) NOT NULL CHECK(content_sha256 ~ '^[a-f0-9]{64}$'),
    justification text NOT NULL CHECK(length(justification) BETWEEN 5 AND 250),
    submitted_by uuid NOT NULL,
    submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    state text NOT NULL DEFAULT 'PROPOSED' CHECK(state IN ('PROPOSED','APPROVED','REJECTED')),
    reviewed_by uuid,
    reviewed_at timestamptz,
    review_reason text CHECK(review_reason IS NULL OR length(review_reason) BETWEEN 5 AND 250),
    PRIMARY KEY(org_id,id),
    FOREIGN KEY(org_id,original_id) REFERENCES integration_outbox(org_id,id),
    FOREIGN KEY(org_id,connector_id,mapping_version) REFERENCES integration_mappings(org_id,connector_id,version),
    FOREIGN KEY(org_id,submitted_by) REFERENCES memberships(org_id,user_id),
    FOREIGN KEY(org_id,reviewed_by) REFERENCES memberships(org_id,user_id),
    CHECK(reviewed_by IS NULL OR reviewed_by<>submitted_by),
    CHECK((state='PROPOSED')=(reviewed_by IS NULL AND reviewed_at IS NULL AND review_reason IS NULL))
);
CREATE UNIQUE INDEX integration_correction_open ON integration_corrections(org_id,original_id) WHERE state IN ('PROPOSED','APPROVED');
CREATE INDEX integration_corrections_recent ON integration_corrections(org_id,submitted_at DESC,id);
GRANT SELECT,INSERT ON integration_corrections TO procure_app;
GRANT UPDATE (state,reviewed_by,reviewed_at,review_reason) ON integration_corrections TO procure_app;
