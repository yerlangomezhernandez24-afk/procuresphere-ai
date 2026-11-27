import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session


def fail(status: int, code: str, message: str, **extra: Any):
    raise HTTPException(status, {"code": code, "message": message, **extra})


def one(db: Session, statement: str, **values):
    return db.execute(text(statement), values).mappings().one_or_none()


def rows(db: Session, statement: str, **values):
    return [dict(row) for row in db.execute(text(statement), values).mappings()]


def run(db: Session, statement: str, **values):
    return db.execute(text(statement), values)


PERMISSIONS = {
    "requester": {"request.write", "request.own", "workflow.write"},
    "approver": {"request.read", "request.review", "procurement.read", "supplier.review", "award.review", "order.approve"},
    "budget_manager": {"budget.write", "commitment.read"},
    "procurement_officer": {"request.read", "request.cancel", "workflow.write", "procurement.read", "supplier.write",
                            "sourcing.write", "order.write", "receipt.write", "commitment.read"},
    "auditor": {"request.read", "audit.read", "procurement.read", "commitment.read", "ap.read", "automation.read", "analytics.read", "integration.read", "integration.correction.review"},
    "receiving_officer": {"procurement.read", "receipt.write", "integration.receipt"},
    "payables_analyst": {"procurement.read", "ap.read", "ap.write", "ap.match", "ap.exception", "workflow.write",
                         "automation.read", "automation.start"},
    "financial_approver": {"procurement.read", "ap.read", "ap.decide", "automation.read", "automation.tasks", "ai.review"},
    "org_admin": {"request.read", "request.cancel", "membership.write", "audit.read", "workflow.write",
                  "procurement.read", "supplier.accounts", "commitment.read", "ap.read", "ap.policy",
                  "automation.read", "automation.publish", "automation.manage", "ai.operate", "ai.knowledge.manage",
                  "analytics.read", "analytics.write", "integration.read", "integration.manage"},
}
BASE = {"workflow.read", "budget.read", "dashboard.read", "ai.use"}


@dataclass(frozen=True)
class Actor:
    user_id: UUID
    org_id: UUID
    roles: tuple[str, ...]
    department_id: UUID | None
    correlation: UUID
    supplier_id: UUID | None = None

    @property
    def permissions(self) -> set[str]:
        if self.supplier_id is not None:
            return {"supplier.portal"}
        return BASE.union(*(PERMISSIONS[role] for role in self.roles))

    def has(self, permission: str) -> bool:
        return permission in self.permissions

    def require(self, permission: str) -> None:
        if not self.has(permission):
            fail(403, "forbidden", "Tu rol no permite realizar esta operación.")

    def bindings(self) -> dict:
        return {"org": self.org_id, "actor": self.user_id}


def audit(db: Session, actor: Actor, action: str, resource: str, resource_id: UUID,
          previous: str | None = None, new: str | None = None, *, metadata: dict | None = None) -> None:
    run(db, """
        INSERT INTO audit_events
          (org_id,id,actor_id,supplier_actor_id,action,resource,resource_id,correlation_id,previous_state,new_state,metadata)
        VALUES (:org,:id,:internal,:external,:action,:resource,:resource_id,:correlation,:previous,:new,CAST(:metadata AS jsonb))
    """, org=actor.org_id, id=uuid4(), action=action, resource=resource,
        internal=actor.user_id if actor.supplier_id is None else None,
        external=actor.user_id if actor.supplier_id is not None else None,
        resource_id=resource_id, correlation=actor.correlation, previous=previous, new=new,
        metadata=json.dumps(metadata or {}, default=str))


def checked_version(current: int, expected: int) -> None:
    if current != expected:
        fail(409, "version_conflict", "Otra edición cambió este registro. Volvé a cargarlo.",
             current_version=current)

