CREATE TABLE workflows (
    id TEXT PRIMARY KEY,
    head_version INTEGER NOT NULL CHECK (head_version >= 1),
    is_example INTEGER NOT NULL CHECK (is_example IN (0, 1)),
    FOREIGN KEY (id, head_version) REFERENCES workflow_revisions(workflow_id, version)
        DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE workflow_revisions (
    workflow_id TEXT NOT NULL REFERENCES workflows(id),
    version INTEGER NOT NULL CHECK (version >= 1),
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('draft', 'ready')),
    graph_json TEXT NOT NULL CHECK (json_valid(graph_json)),
    saved_at TEXT NOT NULL,
    PRIMARY KEY (workflow_id, version)
);

CREATE INDEX workflow_revisions_order ON workflow_revisions(saved_at DESC, workflow_id);

