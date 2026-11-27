from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from ..workflows.contracts import (
    Graph,
    Workflow,
    WorkflowPage,
    WorkflowSummary,
    WorkflowUpdate,
    WorkflowWrite,
)
from ..workflows.repository import StaleRevision
from ..workflows.validation import validate_graph
from .core import Actor, audit, one, rows, run

HEAD = """
    SELECT w.id,w.is_example,r.version,r.name,r.description,r.status,r.graph_json,r.saved_at AS updated_at
    FROM workflows w JOIN workflow_revisions r
      ON w.org_id=r.org_id AND w.id=r.workflow_id AND w.head_version=r.version
"""


def insert_workflow(db: Session, org: UUID, id: UUID, data: WorkflowWrite, *, example: bool) -> None:
    run(db, "INSERT INTO workflows(org_id,id,head_version,is_example) VALUES (:org,:id,1,:example)",
        org=org, id=id, example=example)
    insert_revision(db, org, id, 1, data)


def insert_revision(db: Session, org: UUID, id: UUID, version: int, data: WorkflowWrite,
                    saved_at: datetime | None = None) -> None:
    run(db, """
        INSERT INTO workflow_revisions (org_id,workflow_id,version,name,description,status,graph_json,saved_at)
        VALUES (:org,:id,:version,:name,:description,:status,CAST(:graph AS jsonb),:saved_at)
    """, org=org, id=id, version=version, name=data.name, description=data.description,
        status=data.status, graph=data.graph.model_dump_json(), saved_at=saved_at or datetime.now(UTC))


class TenantWorkflows:
    def __init__(self, db: Session, actor: Actor) -> None:
        self.db = db
        self.actor = actor

    def list(self, limit: int, offset: int) -> WorkflowPage:
        self.actor.require("workflow.read")
        records = rows(self.db, HEAD + """
            WHERE w.org_id=:org ORDER BY r.saved_at DESC,w.id LIMIT :limit OFFSET :offset
        """, org=self.actor.org_id, limit=limit + 1, offset=offset)
        return WorkflowPage(items=[self._summary(row) for row in records[:limit]],
                            next_offset=offset + limit if len(records) > limit else None)

    def get(self, workflow_id: UUID) -> Workflow | None:
        self.actor.require("workflow.read")
        row = one(self.db, HEAD + " WHERE w.org_id=:org AND w.id=:id", org=self.actor.org_id, id=workflow_id)
        if row is None:
            return None
        graph = Graph.model_validate(row["graph_json"])
        return Workflow(**self._summary(row).model_dump(), graph=graph, validation=validate_graph(graph))

    def create(self, data: WorkflowWrite) -> Workflow:
        self.actor.require("workflow.write")
        id = uuid4()
        insert_workflow(self.db, self.actor.org_id, id, data, example=False)
        audit(self.db, self.actor, "workflow.created", "workflow", id, new=data.status)
        return self.get(id)

    def update(self, workflow_id: UUID, data: WorkflowUpdate) -> Workflow | None:
        self.actor.require("workflow.write")
        args = {"org": self.actor.org_id, "id": workflow_id}
        row = one(self.db, """
            SELECT head_version FROM workflows WHERE org_id=:org AND id=:id FOR UPDATE
        """, **args)
        if row is None:
            return None
        head = row["head_version"]
        if head != data.version:
            raise StaleRevision(head)
        previous = self.get(workflow_id)
        insert_revision(self.db, self.actor.org_id, workflow_id, head + 1, data)
        run(self.db, "UPDATE workflows SET head_version=:version WHERE org_id=:org AND id=:id",
            **args, version=head + 1)
        audit(self.db, self.actor, "workflow.updated", "workflow", workflow_id, previous.status, data.status)
        return self.get(workflow_id)

    @staticmethod
    def _summary(row) -> WorkflowSummary:
        return WorkflowSummary.model_validate({key: value for key, value in row.items() if key != "graph_json"})

