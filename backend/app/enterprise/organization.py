from uuid import UUID, uuid4

from fastapi import APIRouter

from .auth import DB, HASHER, Principal
from .budgets import Limit, Offset
from .contracts import (
    AuditPage,
    CostCenterView,
    Dashboard,
    MemberChange,
    MemberView,
    Named,
    NewMember,
)
from .core import Actor, audit, fail, one, rows, run

router = APIRouter(tags=["organization"])
MEMBER_VIEW = """
    SELECT u.id,u.email,u.name,m.roles,m.department_id,m.active AND u.active AS active
    FROM memberships m JOIN users u ON u.id=m.user_id
"""
AUDIT_VIEW = """
    SELECT e.id,e.org_id,coalesce(e.actor_id,e.supplier_actor_id) AS actor_id,u.name AS actor,
           e.action,e.resource,e.resource_id,e.correlation_id,e.previous_state,e.new_state,e.occurred_at,
           e.outcome,e.metadata,CASE WHEN e.actor_id IS NULL THEN 'supplier' ELSE 'internal' END AS actor_kind
    FROM audit_events e JOIN users u ON u.id=coalesce(e.actor_id,e.supplier_actor_id)
"""


@router.get("/departments")
def departments(db: DB, actor: Principal) -> list[Named]:
    return rows(db, """
        SELECT id,name FROM departments WHERE org_id=:org ORDER BY name,id
    """, org=actor.org_id)


@router.get("/cost-centers")
def cost_centers(db: DB, actor: Principal) -> list[CostCenterView]:
    return rows(db, """
        SELECT id,name,code,department_id FROM cost_centers WHERE org_id=:org ORDER BY code,id
    """, org=actor.org_id)


@router.get("/memberships")
def list_memberships(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0) -> list[MemberView]:
    actor.require("membership.write")
    return rows(db, MEMBER_VIEW + """
        WHERE m.org_id=:org ORDER BY u.name,u.id LIMIT :limit OFFSET :offset
    """, org=actor.org_id, limit=limit, offset=offset)


def require_department(db: DB, actor: Actor, dept: UUID | None):
    if dept is not None and one(db, """
        SELECT id FROM departments WHERE org_id=:org AND id=:dept
    """, org=actor.org_id, dept=dept) is None:
        fail(422, "invalid_department", "El departamento debe pertenecer a la organización.")


def member_view(db: DB, org: UUID, user: UUID) -> MemberView:
    result = one(db, MEMBER_VIEW + " WHERE m.org_id=:org AND m.user_id=:user", org=org, user=user)
    if result is None:
        fail(404, "membership_not_found", "No se encontró la membresía.")
    return MemberView(**result)


@router.post("/memberships", status_code=201)
def add_membership(data: NewMember, db: DB, actor: Principal) -> MemberView:
    actor.require("membership.write")
    require_department(db, actor, data.department_id)
    user_id = uuid4()
    created = run(db, """
        INSERT INTO users(id,email,name,password_hash) VALUES (:id,:email,:name,:hash)
        ON CONFLICT(email) DO NOTHING RETURNING id
    """, id=user_id, email=data.email, name=data.name, hash=HASHER.hash(data.password)).scalar_one_or_none()
    if created is None:
        fail(409, "account_unavailable", "No se pudo dar de alta esa cuenta.")
    run(db, """
        INSERT INTO memberships(org_id,user_id,roles,department_id)
        VALUES (:org,:id,:roles,:dept)
    """, org=actor.org_id, id=user_id, roles=sorted(data.roles), dept=data.department_id)
    audit(db, actor, "membership.created", "membership", user_id, new="ACTIVE")
    return member_view(db, actor.org_id, user_id)


@router.put("/memberships/{user_id}")
def update_membership(user_id: UUID, data: MemberChange, db: DB, actor: Principal) -> MemberView:
    actor.require("membership.write")
    run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))",
        key=f"procuresphere:membership:{actor.org_id}")
    # Another administrator may have changed this actor while the write waited on the organization.
    caller = member_view(db, actor.org_id, actor.user_id)
    if not caller.active or "org_admin" not in caller.roles:
        fail(403, "forbidden", "Tu membresía ya no permite administrar cuentas.")
    existing = member_view(db, actor.org_id, user_id)
    require_department(db, actor, data.department_id)
    if existing.active and "org_admin" in existing.roles and (not data.active or "org_admin" not in data.roles):
        remaining = run(db, """
            SELECT count(*) FROM memberships m JOIN users u ON u.id=m.user_id
            WHERE m.org_id=:org AND m.active AND u.active AND 'org_admin'=ANY(m.roles) AND m.user_id<>:user
        """, org=actor.org_id, user=user_id).scalar_one()
        if remaining == 0:
            fail(409, "last_admin", "La organización requiere al menos una cuenta administradora activa.")
    run(db, """
        UPDATE memberships SET roles=:roles,department_id=:dept,active=:active
        WHERE org_id=:org AND user_id=:user
    """, org=actor.org_id, user=user_id, roles=sorted(data.roles), dept=data.department_id, active=data.active)
    audit(db, actor, "membership.updated", "membership", user_id,
          "ACTIVE" if existing.active else "DISABLED", "ACTIVE" if data.active else "DISABLED")
    return member_view(db, actor.org_id, user_id)


@router.get("/audit-events")
def audit_log(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0) -> AuditPage:
    actor.require("audit.read")
    data = rows(db, AUDIT_VIEW + """
        WHERE e.org_id=:org ORDER BY e.occurred_at DESC,e.id LIMIT :limit OFFSET :offset
    """, org=actor.org_id, limit=limit + 1, offset=offset)
    return AuditPage(items=data[:limit], next_offset=offset + limit if len(data) > limit else None)


@router.get("/dashboard")
def dashboard(db: DB, actor: Principal) -> Dashboard:
    actor.require("dashboard.read")
    counts = one(db, """
        SELECT count(*) FILTER (WHERE status IN ('SUBMITTED','UNDER_REVIEW')) AS pending,
               count(*) FILTER (WHERE status='APPROVED') AS approved,
               count(*) FILTER (WHERE status='REJECTED') AS rejected
        FROM requisitions WHERE org_id=:org AND (:all_requests OR requester_id=:actor)
    """, **actor.bindings(), all_requests=actor.has("request.read"))
    totals = rows(db, """
        SELECT currency, sum(allocated) AS allocated, sum(reserved-committed) AS reserved,sum(committed) AS committed,
            sum(allocated)-sum(reserved) AS available
        FROM budgets WHERE org_id=:org AND active AND current_date BETWEEN starts_on AND ends_on
        GROUP BY currency ORDER BY currency
    """, org=actor.org_id)
    activity = rows(db, AUDIT_VIEW + """
        WHERE e.org_id=:org AND (:all_activity OR e.actor_id=:actor)
        ORDER BY e.occurred_at DESC,e.id LIMIT 8
    """, **actor.bindings(), all_activity=actor.has("audit.read"))
    return Dashboard(**counts, budget=totals, activity=activity)

