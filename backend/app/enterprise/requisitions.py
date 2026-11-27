import json
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Header, Query
from sqlalchemy import text

from .auth import DB, Principal, digest
from .budgets import RESERVATION_VIEW, Limit, Offset, budget_view, effective_budget
from .contracts import (
    Rejection,
    ReqDetail,
    ReqInput,
    ReqPage,
    ReqUpdate,
    Status,
    Transition,
    TransitionResult,
)
from .core import Actor, audit, checked_version, fail, one, rows, run

router = APIRouter(prefix="/requisitions", tags=["requisitions"])
Operation = Literal["submit", "review", "approve", "reject", "cancel"]
TRANSITIONS = {
    "submit": ({"DRAFT"}, "SUBMITTED"),
    "review": ({"SUBMITTED"}, "UNDER_REVIEW"),
    "approve": ({"UNDER_REVIEW"}, "APPROVED"),
    "reject": ({"UNDER_REVIEW"}, "REJECTED"),
    "cancel": ({"DRAFT", "SUBMITTED", "UNDER_REVIEW"}, "CANCELLED"),
}
REQ_VIEW = """
    SELECT r.id, r.number, r.requester_id, u.name AS requester, r.department_id,
           d.name AS department, r.cost_center_id, c.code AS cost_center, r.justification,
           r.priority, r.needed_on, r.currency, r.total, r.status, r.version, r.created_at, r.updated_at
    FROM requisitions r JOIN users u ON u.id=r.requester_id
    JOIN departments d ON d.id=r.department_id AND d.org_id=r.org_id
    JOIN cost_centers c ON c.id=r.cost_center_id AND c.org_id=r.org_id
"""


def scope(actor: Actor) -> dict:
    if not actor.has("request.read"):
        actor.require("request.own")
    return {**actor.bindings(), "all_requests": actor.has("request.read")}


def requisition_view(db: DB, actor: Actor, req_id: UUID) -> ReqDetail:
    filters = {**scope(actor), "id": req_id}
    record = one(db, REQ_VIEW + " WHERE r.org_id=:org AND r.id=:id AND (:all_requests OR r.requester_id=:actor)",
                 **filters)
    if record is None:
        fail(404, "request_not_found", "No se encontró la solicitud.")
    params = {"org": actor.org_id, "id": req_id}
    lines = rows(db, """
        SELECT position, description, quantity, unit_cost, total FROM requisition_lines
        WHERE org_id=:org AND requisition_id=:id ORDER BY position
    """, **params)
    decisions = rows(db, """
        SELECT d.actor_id,u.name AS actor,d.decision,d.reason,d.previous_status,d.occurred_at
        FROM approval_decisions d JOIN users u ON u.id=d.actor_id
        WHERE d.org_id=:org AND d.requisition_id=:id
    """, **params)
    reservation = one(db, RESERVATION_VIEW + " WHERE org_id=:org AND requisition_id=:id", **params)
    budget = budget_view(db, actor.org_id, reservation["budget_id"]) if reservation else effective_budget(
        db, actor.org_id, record["cost_center_id"], record["currency"], record["needed_on"],
    )
    return ReqDetail(**record, lines=lines, budget=budget,
                     reservation=dict(reservation) if reservation else None, decisions=decisions)


def assert_cost_center(db: DB, actor: Actor, data: ReqInput):
    if actor.department_id is not None and data.department_id != actor.department_id:
        fail(403, "department_forbidden", "Tu membresía restringe el departamento de las solicitudes.")
    center = one(db, """
        SELECT id FROM cost_centers WHERE org_id=:org AND department_id=:dept AND id=:id
    """, org=actor.org_id, dept=data.department_id, id=data.cost_center_id)
    if center is None:
        fail(422, "invalid_cost_center", "El centro de costo debe pertenecer al departamento de la organización.")


def req_values(data: ReqInput) -> dict:
    return {**data.model_dump(exclude={"lines", "version"}), "total": data.total}


def replace_lines(db: DB, org_id: UUID, req_id: UUID, data: ReqInput):
    db.execute(
        text("""
            INSERT INTO requisition_lines (org_id,requisition_id,position,description,quantity,unit_cost)
            VALUES (:org,:id,:position,:description,:quantity,:unit_cost)
        """),
        [{"org": org_id, "id": req_id, "position": i, **line.model_dump()} for i, line in enumerate(data.lines, 1)],
    )


def locked_request(db: DB, actor: Actor, req_id: UUID, *, owner_only: bool = False):
    row = one(db, """
        SELECT * FROM requisitions WHERE org_id=:org AND id=:id AND (NOT :owner_only OR requester_id=:actor)
        FOR UPDATE
    """, **actor.bindings(), id=req_id, owner_only=owner_only)
    if row is None:
        fail(404, "request_not_found", "No se encontró la solicitud.")
    return row


@router.get("")
def list_requisitions(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0,
                      status: Status | None = None, inbox: Annotated[bool, Query()] = False) -> ReqPage:
    if inbox:
        actor.require("request.review")
    records = rows(db, REQ_VIEW + """
        WHERE r.org_id=:org AND (:all_requests OR r.requester_id=:actor)
          AND (CAST(:status AS text) IS NULL OR r.status=:status)
          AND (NOT :inbox OR (r.status IN ('SUBMITTED','UNDER_REVIEW') AND r.requester_id<>:actor))
        ORDER BY r.updated_at DESC,r.id LIMIT :limit OFFSET :offset
    """, **scope(actor), status=status, inbox=inbox, limit=limit + 1, offset=offset)
    return ReqPage(items=[{k: v for k, v in item.items() if k != "justification"} for item in records[:limit]],
                   next_offset=offset + limit if len(records) > limit else None)


@router.post("", status_code=201)
def create_requisition(data: ReqInput, db: DB, actor: Principal) -> ReqDetail:
    actor.require("request.write")
    assert_cost_center(db, actor, data)
    req_id = uuid4()
    run(db, """
        INSERT INTO requisitions (org_id,id,requester_id,department_id,cost_center_id,justification,
                                  priority,needed_on,currency,total)
        VALUES (:org,:id,:actor,:department_id,:cost_center_id,:justification,:priority,:needed_on,:currency,:total)
    """, **actor.bindings(), id=req_id, **req_values(data))
    replace_lines(db, actor.org_id, req_id, data)
    audit(db, actor, "requisition.created", "requisition", req_id, new="DRAFT")
    return requisition_view(db, actor, req_id)


@router.get("/{req_id}")
def get_requisition(req_id: UUID, db: DB, actor: Principal) -> ReqDetail:
    return requisition_view(db, actor, req_id)


@router.put("/{req_id}")
def edit_requisition(req_id: UUID, data: ReqUpdate, db: DB, actor: Principal) -> ReqDetail:
    actor.require("request.write")
    req = locked_request(db, actor, req_id, owner_only=True)
    checked_version(req["version"], data.version)
    if req["status"] != "DRAFT":
        fail(409, "invalid_transition", "Solo se pueden editar solicitudes en borrador.")
    assert_cost_center(db, actor, data)
    run(db, """
        UPDATE requisitions SET department_id=:department_id,cost_center_id=:cost_center_id,
            justification=:justification,priority=:priority,needed_on=:needed_on,currency=:currency,
            total=:total,version=version+1,updated_at=now()
        WHERE org_id=:org AND id=:id
    """, org=actor.org_id, id=req_id, **req_values(data))
    run(db, "DELETE FROM requisition_lines WHERE org_id=:org AND requisition_id=:id", org=actor.org_id, id=req_id)
    replace_lines(db, actor.org_id, req_id, data)
    audit(db, actor, "requisition.updated", "requisition", req_id, "DRAFT", "DRAFT")
    return requisition_view(db, actor, req_id)


def reserve(db: DB, actor: Actor, req_id: UUID, req) -> UUID:
    budget = one(db, """
        SELECT id,allocated,reserved FROM budgets WHERE org_id=:org AND cost_center_id=:center
            AND currency=:currency AND active AND :needed_on BETWEEN starts_on AND ends_on
        FOR UPDATE
    """, org=actor.org_id, center=req["cost_center_id"], currency=req["currency"], needed_on=req["needed_on"])
    if budget is None:
        fail(409, "budget_unavailable", "Falta un presupuesto activo para el centro, moneda y fecha requerida.")
    if budget["allocated"] - budget["reserved"] < req["total"]:
        fail(409, "insufficient_budget", "El saldo disponible resulta insuficiente para aprobar la solicitud.")
    reservation_id = uuid4()
    values = {"org": actor.org_id, "id": reservation_id, "req": req_id, "budget": budget["id"],
              "center": req["cost_center_id"], "currency": req["currency"], "amount": req["total"]}
    run(db, """
        UPDATE budgets SET reserved=reserved+:amount,version=version+1 WHERE org_id=:org AND id=:budget
    """, **values)
    run(db, """
        INSERT INTO budget_reservations (org_id,id,requisition_id,budget_id,cost_center_id,currency,amount)
        VALUES (:org,:id,:req,:budget,:center,:currency,:amount)
    """, **values)
    audit(db, actor, "budget.reserved", "budget_reservation", reservation_id, new="HELD")
    return reservation_id


def transition(db: DB, actor: Actor, req_id: UUID, data: Transition, op: Operation,
               key: str | None = None) -> TransitionResult:
    is_staff_cancel = op == "cancel" and actor.has("request.cancel")
    if op in {"review", "approve", "reject"}:
        actor.require("request.review")
    elif not is_staff_cancel:
        actor.require("request.write")
    req = locked_request(db, actor, req_id, owner_only=op == "submit" or (op == "cancel" and not is_staff_cancel))
    if op in {"review", "approve", "reject"} and req["requester_id"] == actor.user_id:
        fail(403, "self_approval_forbidden", "La revisión y decisión requieren una persona distinta del solicitante.")

    bindings = {**actor.bindings(), "id": req_id}
    if key is not None:
        bindings |= {"key": digest(key), "fingerprint": digest(data.model_dump_json())}
        record = one(db, """
            SELECT actor_id,fingerprint,result FROM idempotency_records
            WHERE org_id=:org AND requisition_id=:id AND operation='approve' AND key_hash=:key
        """, **bindings)
        if record:
            if record["actor_id"] != actor.user_id or record["fingerprint"] != bindings["fingerprint"]:
                fail(409, "idempotency_conflict", "La clave ya se utilizó con una operación diferente.")
            return TransitionResult.model_validate(record["result"])

    checked_version(req["version"], data.version)
    allowed, target = TRANSITIONS[op]
    if req["status"] not in allowed:
        fail(409, "invalid_transition", "El estado actual no permite esa acción.")
    reservation_id = reserve(db, actor, req_id, req) if op == "approve" else None
    if op in {"approve", "reject"}:
        run(db, """
            INSERT INTO approval_decisions (org_id,requisition_id,actor_id,decision,reason,previous_status)
            VALUES (:org,:id,:actor,:decision,:reason,:previous)
        """, **bindings, decision=target, reason=data.reason, previous=req["status"])
    version = run(db, """
        UPDATE requisitions SET status=:state, version=version+1, updated_at=now()
        WHERE org_id=:org AND id=:id RETURNING version
    """, **bindings, state=target).scalar_one()
    audit(db, actor, "requisition." + op, "requisition", req_id, req["status"], target)
    result = TransitionResult(id=req_id, status=target, version=version, reservation_id=reservation_id)
    if key is not None:
        run(db, """
            INSERT INTO idempotency_records (org_id,requisition_id,operation,key_hash,fingerprint,actor_id,result)
            VALUES (:org,:id,'approve',:key,:fingerprint,:actor,CAST(:result AS jsonb))
        """, **bindings, result=json.dumps(result.model_dump(mode="json")))
    return result


@router.post("/{req_id}/submit")
def submit(req_id: UUID, data: Transition, db: DB, actor: Principal) -> TransitionResult:
    return transition(db, actor, req_id, data, "submit")


@router.post("/{req_id}/review")
def review(req_id: UUID, data: Transition, db: DB, actor: Principal) -> TransitionResult:
    return transition(db, actor, req_id, data, "review")


@router.post("/{req_id}/approve")
def approve(req_id: UUID, data: Transition, db: DB, actor: Principal,
            idempotency_key: Annotated[str, Header(min_length=8, max_length=128,
                                                  pattern=r"^[a-zA-Z0-9_.:-]+$")]) -> TransitionResult:
    return transition(db, actor, req_id, data, "approve", idempotency_key)


@router.post("/{req_id}/reject")
def reject(req_id: UUID, data: Rejection, db: DB, actor: Principal) -> TransitionResult:
    return transition(db, actor, req_id, data, "reject")


@router.post("/{req_id}/cancel")
def cancel(req_id: UUID, data: Transition, db: DB, actor: Principal) -> TransitionResult:
    return transition(db, actor, req_id, data, "cancel")

