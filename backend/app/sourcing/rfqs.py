from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter
from pydantic import AwareDatetime, Field, model_validator
from sqlalchemy.orm import Session

from ..enterprise.auth import DB, APIModel, Principal
from ..enterprise.budgets import Limit, Offset
from ..enterprise.contracts import Version
from ..enterprise.core import Actor, audit, checked_version, fail, one, rows, run
from .common import (
    Command,
    Key,
    Label,
    Mutation,
    Notes,
    Page,
    Record,
    idem_args,
    packed,
    paged,
    public,
    replay,
    require_state,
    save_result,
)
from .suppliers import eligible_supplier
from .views import RFQPage, WorkspaceView

router = APIRouter(prefix="/rfqs", tags=["sourcing"])


class Weights(APIModel):
    price: int = Field(default=70, ge=0, le=100)
    delivery: int = Field(default=30, ge=0, le=100)
    quality: int = Field(default=0, ge=0, le=100)

    @model_validator(mode="after")
    def sum_to_100(self):
        if self.price + self.delivery + self.quality != 100:
            raise ValueError("Los pesos deben sumar 100.")
        return self


class Requirement(APIModel):
    position: int = Field(ge=1, le=50)
    unit: Literal["EACH", "SERVICE", "KG", "HOUR"] = "EACH"
    details: Notes = ""


class RFQInput(APIModel):
    description: Label
    category: Label
    deadline: AwareDatetime
    suppliers: list[UUID] = Field(default_factory=list, max_length=25)
    requirements: list[Requirement] = Field(default_factory=list, max_length=50)
    weights: Weights = Field(default_factory=Weights)


class RFQCreate(RFQInput):
    req_id: UUID


class RFQEdit(RFQInput):
    version: Version


def find_rfq(db: Session, org: UUID, id: UUID, *, lock: bool = False):
    record = one(db, "SELECT * FROM rfqs WHERE org_id=:org AND id=:id" + (" FOR UPDATE" if lock else ""),
                 org=org, id=id)
    if record is None:
        fail(404, "rfq_not_found", "No se encontró la RFQ.")
    return record


def invited(db: Session, actor: Actor, id: UUID, *, lock: bool = False):
    binding = {"org": actor.org_id, "id": id, "supplier": actor.supplier_id}
    if not one(db, """
        SELECT i.rfq_id FROM rfq_invitations i JOIN rfqs r ON r.org_id=i.org_id AND r.id=i.rfq_id
        WHERE i.org_id=:org AND i.rfq_id=:id AND i.supplier_id=:supplier AND r.opened_at IS NOT NULL
    """, **binding):
        fail(404, "rfq_not_found", "No se encontró una invitación a esta RFQ.")
    return find_rfq(db, actor.org_id, id, lock=lock)


def require_window(rfq) -> None:
    if rfq["state"] != "OPEN" or rfq["deadline"] <= datetime.now(UTC):
        fail(409, "quotation_closed", "La ventana de cotización ya cerró.")


def make_lines(base: list, requirements: list[Requirement]):
    overrides = {entry.position: entry for entry in requirements}
    if len(overrides) != len(requirements) or overrides.keys() - {row["position"] for row in base}:
        fail(422, "invalid_requirements", "Usá posiciones únicas de la solicitud aprobada.")
    result = []
    for row in base:
        requirement = overrides.get(row["position"])
        unit = requirement.unit if requirement else row.get("unit", "EACH")
        if unit == "EACH" and "." in str(row["quantity"]) and str(row["quantity"]).split(".")[1].strip("0"):
            fail(422, "fractional_unit", "Elegí una unidad divisible para una cantidad fraccionaria.")
        result.append({"position": row["position"], "description": row["description"], "quantity": row["quantity"],
                       "unit": unit, "details": requirement.details if requirement else row.get("details", "")})
    return result


def set_invitations(db: DB, org: UUID, id: UUID, suppliers: list[UUID]):
    if len(set(suppliers)) != len(suppliers):
        fail(422, "duplicate_invitation", "Cada proveedor puede aparecer una sola vez.")
    for supplier_id in sorted(suppliers):
        eligible_supplier(db, org, supplier_id)
    run(db, "DELETE FROM rfq_invitations WHERE org_id=:org AND rfq_id=:id", org=org, id=id)
    for supplier_id in suppliers:
        run(db, "INSERT INTO rfq_invitations VALUES (:org,:id,:supplier)", org=org, id=id, supplier=supplier_id)


def read_rfq(db: DB, org: UUID, current) -> Record:
    request_number = one(db, "SELECT number FROM requisitions WHERE org_id=:org AND id=:id",
                         org=org, id=current["req_id"])["number"]
    return public({"rfq": {**current, "request_number": request_number}, "invitations": rows(db, """
        SELECT s.id,s.trade_name,s.state FROM rfq_invitations i JOIN suppliers s ON s.org_id=i.org_id AND s.id=i.supplier_id
        WHERE i.org_id=:org AND i.rfq_id=:id ORDER BY s.trade_name,s.id
    """, org=org, id=current["id"]), "award": one(db, """
        SELECT * FROM sourcing_awards WHERE org_id=:org AND rfq_id=:id AND state IN ('PROPOSED','CONFIRMED')
    """, org=org, id=current["id"])})


@router.get("", response_model=RFQPage)
def list_rfqs(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0) -> Page:
    actor.require("procurement.read")
    return paged(rows(db, """
        SELECT r.id,r.description,r.category,r.currency,r.state,r.deadline,r.version,q.number AS request_number
        FROM rfqs r JOIN requisitions q ON q.org_id=r.org_id AND q.id=r.req_id
        WHERE r.org_id=:org ORDER BY r.updated_at DESC,r.id LIMIT :limit OFFSET :offset
    """, org=actor.org_id, limit=limit+1, offset=offset), limit, offset)


@router.get("/{rfq_id}", response_model=WorkspaceView)
def detail(rfq_id: UUID, db: DB, actor: Principal) -> Record:
    actor.require("procurement.read")
    return read_rfq(db, actor.org_id, find_rfq(db, actor.org_id, rfq_id))


@router.post("", status_code=201, response_model=WorkspaceView)
def create(data: RFQCreate, db: DB, actor: Principal) -> Record:
    actor.require("sourcing.write")
    req = one(db, """
        SELECT r.status,r.currency FROM requisitions r
        JOIN budget_reservations b ON b.org_id=r.org_id AND b.requisition_id=r.id
        WHERE r.org_id=:org AND r.id=:id FOR UPDATE OF r
    """, org=actor.org_id, id=data.req_id)
    if req is None or req["status"] != "APPROVED":
        fail(409, "requisition_not_eligible", "Se requiere una solicitud aprobada con reserva del tenant activo.")
    if one(db, "SELECT id FROM rfqs WHERE org_id=:org AND req_id=:req", org=actor.org_id, req=data.req_id):
        fail(409, "duplicate_rfq", "La solicitud ya originó una RFQ.")
    lines = rows(db, """
        SELECT position,description,quantity FROM requisition_lines WHERE org_id=:org AND requisition_id=:id
        ORDER BY position
    """, org=actor.org_id, id=data.req_id)
    id = uuid4()
    current = one(db, """
        INSERT INTO rfqs(org_id,id,req_id,owner_id,description,category,currency,deadline,lines,weights)
        VALUES (:org,:id,:req,:actor,:description,:category,:currency,:deadline,CAST(:lines AS jsonb),CAST(:weights AS jsonb))
        RETURNING *
    """, **actor.bindings(), id=id, req=data.req_id, currency=req["currency"],
        description=data.description, category=data.category, deadline=data.deadline,
        lines=packed(make_lines(lines, data.requirements)), weights=data.weights.model_dump_json())
    set_invitations(db, actor.org_id, id, data.suppliers)
    audit(db, actor, "rfq.created", "rfq", id, new="DRAFT", metadata={"request_id": data.req_id})
    return read_rfq(db, actor.org_id, current)


@router.put("/{rfq_id}", response_model=WorkspaceView)
def edit(rfq_id: UUID, data: RFQEdit, db: DB, actor: Principal) -> Record:
    actor.require("sourcing.write")
    current = find_rfq(db, actor.org_id, rfq_id, lock=True)
    checked_version(current["version"], data.version)
    require_state(current["state"], {"DRAFT"})
    set_invitations(db, actor.org_id, rfq_id, data.suppliers)
    after = one(db, """
        UPDATE rfqs SET description=:description,category=:category,deadline=:deadline,lines=CAST(:lines AS jsonb),
         weights=CAST(:weights AS jsonb),version=version+1,updated_at=now()
        WHERE org_id=:org AND id=:id RETURNING *
    """, org=actor.org_id, id=rfq_id, description=data.description, category=data.category,
        deadline=data.deadline, lines=packed(make_lines(current["lines"], data.requirements)),
        weights=data.weights.model_dump_json())
    audit(db, actor, "rfq.updated", "rfq", rfq_id, "DRAFT", "DRAFT")
    return read_rfq(db, actor.org_id, after)


@router.post("/{rfq_id}/lifecycle/{action}")
def lifecycle(rfq_id: UUID, action: Literal["publish", "close", "evaluate", "cancel"],
              data: Command, db: DB, actor: Principal, idempotency_key: Key) -> Mutation:
    actor.require("sourcing.write")
    item = find_rfq(db, actor.org_id, rfq_id, lock=True)
    args = idem_args(actor, "rfq." + action, rfq_id, idempotency_key, data)
    if cached := replay(db, args):
        return cached
    checked_version(item["version"], data.version)
    allowed, target = {
        "publish": ({"DRAFT"}, "OPEN"), "close": ({"OPEN"}, "CLOSED"),
        "evaluate": ({"CLOSED"}, "EVALUATING"), "cancel": ({"DRAFT", "OPEN", "CLOSED", "EVALUATING"}, "CANCELLED"),
    }[action]
    require_state(item["state"], allowed)
    if action == "publish":
        if item["deadline"] <= datetime.now(UTC):
            fail(409, "invalid_deadline", "La fecha límite debe estar en el futuro.")
        recipients = rows(db, "SELECT supplier_id FROM rfq_invitations WHERE org_id=:org AND rfq_id=:id ORDER BY supplier_id",
                          org=actor.org_id, id=rfq_id)
        if not recipients or not item["lines"]:
            fail(409, "incomplete_rfq", "La publicación requiere líneas y proveedores invitados.")
        for recipient in recipients:
            eligible_supplier(db, actor.org_id, recipient["supplier_id"])
    if action == "cancel":
        if not data.reason:
            fail(422, "reason_required", "Registrá el motivo de cancelación.")
        if one(db, "SELECT id FROM sourcing_awards WHERE org_id=:org AND rfq_id=:id AND state='PROPOSED'",
               org=actor.org_id, id=rfq_id):
            fail(409, "award_pending", "Resuelve la propuesta de adjudicación antes de cancelar.")
    changed = one(db, """
        UPDATE rfqs SET state=:target,version=version+1,updated_at=now(),
          opened_at=CASE WHEN :target='OPEN' THEN clock_timestamp() ELSE opened_at END,
          publication_version=CASE WHEN :target='OPEN' THEN version+1 ELSE publication_version END
        WHERE org_id=:org AND id=:id RETURNING version
    """, org=actor.org_id, id=rfq_id, target=target)
    audit(db, actor, "rfq." + action, "rfq", rfq_id, item["state"], target, metadata={"reason": data.reason})
    return save_result(db, args, Mutation(id=rfq_id, state=target, version=changed["version"]))
