from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter
from sqlalchemy.orm import Session

from ..enterprise.auth import DB, APIModel, Principal, SupplierPrincipal
from ..enterprise.budgets import Limit, Offset
from ..enterprise.contracts import Version
from ..enterprise.core import Actor, audit, checked_version, fail, one, rows, run
from .common import (
    Command,
    Key,
    Mutation,
    Page,
    Record,
    different,
    idem_args,
    money,
    packed,
    paged,
    public,
    replay,
    require_state,
    save_result,
)
from .suppliers import eligible_supplier
from .views import OrderDetail, OrderPage, PortalOrderDetail

router = APIRouter(prefix="/purchase-orders", tags=["purchase orders"])
portal_orders = APIRouter(prefix="/supplier-portal/purchase-orders", tags=["supplier portal"])
RECEIVABLE = {"ISSUED", "ACKNOWLEDGED", "PARTIALLY_RECEIVED"}
ORDER_ROWS = """
    SELECT p.id,p.number,p.supplier_id,p.state,p.currency,p.total,p.expected_on,p.version,p.issued_at,
           s.trade_name AS supplier
    FROM purchase_orders p JOIN suppliers s ON p.org_id=s.org_id AND p.supplier_id=s.id
"""


class OrderCreate(APIModel):
    award_id: UUID
    expected_on: date


class OrderEdit(APIModel):
    version: Version
    expected_on: date


def find_order(db: Session, org: UUID, id: UUID, *, lock: bool = False, supplier: UUID | None = None):
    text = "SELECT * FROM purchase_orders WHERE org_id=:org AND id=:id"
    values = {"org": org, "id": id}
    if supplier is not None:
        text += " AND supplier_id=:supplier AND issued_at IS NOT NULL"
        values["supplier"] = supplier
    item = one(db, text + (" FOR UPDATE" if lock else ""), **values)
    if item is None:
        fail(404, "order_not_found", "No se encontró la orden.")
    return item


def lines_for(db: DB, order):
    return rows(db, """
        SELECT position,description,quantity,unit,pricing,total,accepted,rejected,cancelled,
               quantity-accepted-cancelled AS pending
        FROM purchase_order_lines WHERE org_id=:org AND order_id=:id ORDER BY position
    """, org=order["org_id"], id=order["id"])


def order_view(db: DB, order, *, external: bool = False):
    values = {"org": order["org_id"], "id": order["id"]}
    visible = dict(order)
    if not external:
        visible["supplier"] = one(db, "SELECT trade_name FROM suppliers WHERE org_id=:org AND id=:id",
                                  org=order["org_id"], id=order["supplier_id"])["trade_name"]
    if external:
        visible = {k: visible[k] for k in ("id", "number", "supplier_id", "currency", "total", "terms",
                                            "expected_on", "issued_at", "state", "version")}
    receipts = rows(db, """
        SELECT id,delivery_reference,received_at FROM goods_receipts
        WHERE org_id=:org AND order_id=:id ORDER BY received_at,id
    """, **values)
    result = {"order": visible, "lines": lines_for(db, order), "receipts": receipts}
    if not external:
        result["commitment"] = one(db, """
            SELECT budget_id,original,held,currency FROM budget_commitments WHERE org_id=:org AND order_id=:id
        """, **values)
        result["history"] = rows(db, """
            SELECT a.action,a.previous_state,a.new_state,a.metadata,a.occurred_at,a.correlation_id,u.name AS actor
            FROM audit_events a JOIN users u ON u.id=coalesce(a.actor_id,a.supplier_actor_id)
            WHERE a.org_id=:org AND a.resource='purchase_order' AND a.resource_id=:id
            ORDER BY a.occurred_at,a.id
        """, **values)
    return public(result)


@router.get("", response_model=OrderPage)
def list_orders(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0) -> Page:
    actor.require("procurement.read")
    return paged(rows(db, ORDER_ROWS + " WHERE p.org_id=:org ORDER BY p.updated_at DESC,p.id LIMIT :limit OFFSET :offset",
                      org=actor.org_id, limit=limit+1, offset=offset), limit, offset)


@portal_orders.get("", response_model=OrderPage)
def list_supplier_orders(db: DB, actor: SupplierPrincipal, limit: Limit = 40, offset: Offset = 0) -> Page:
    return paged(rows(db, ORDER_ROWS + """
        WHERE p.org_id=:org AND p.supplier_id=:supplier AND p.issued_at IS NOT NULL
        ORDER BY p.updated_at DESC,p.id LIMIT :limit OFFSET :offset
    """, org=actor.org_id, supplier=actor.supplier_id, limit=limit+1, offset=offset), limit, offset)


@router.get("/{order_id}", response_model=OrderDetail)
def get_order(order_id: UUID, db: DB, actor: Principal) -> Record:
    actor.require("procurement.read")
    return order_view(db, find_order(db, actor.org_id, order_id))


@portal_orders.get("/{order_id}", response_model=PortalOrderDetail)
def get_supplier_order(order_id: UUID, db: DB, actor: SupplierPrincipal) -> Record:
    return order_view(db, find_order(db, actor.org_id, order_id, supplier=actor.supplier_id), external=True)


@router.post("", status_code=201)
def create_order(data: OrderCreate, db: DB, actor: Principal, idempotency_key: Key) -> Mutation:
    actor.require("order.write")
    source = one(db, """
        SELECT a.id,a.rfq_id,a.supplier_id,a.quote_id,a.state,q.total,q.currency,q.terms,q.lines,q.valid_until,
               r.req_id,b.id AS reservation,b.budget_id,b.cost_center_id,b.amount AS reserved
        FROM sourcing_awards a JOIN quote_revisions q ON q.org_id=a.org_id AND q.id=a.quote_id
        JOIN rfqs r ON r.org_id=a.org_id AND r.id=a.rfq_id
        JOIN budget_reservations b ON b.org_id=r.org_id AND b.requisition_id=r.req_id
        WHERE a.org_id=:org AND a.id=:id FOR UPDATE OF a
    """, org=actor.org_id, id=data.award_id)
    if source is None:
        fail(404, "award_not_found", "No se encontró una adjudicación con reserva.")
    args = idem_args(actor, "order.create", data.award_id, idempotency_key, data)
    if cached := replay(db, args):
        return cached
    require_state(source["state"], {"CONFIRMED"})
    if one(db, "SELECT id FROM purchase_orders WHERE org_id=:org AND award_id=:id", org=actor.org_id, id=data.award_id):
        fail(409, "duplicate_order", "La adjudicación ya originó una orden.")
    eligible_supplier(db, actor.org_id, source["supplier_id"])
    require_offer_valid(source["valid_until"])
    if source["total"] > source["reserved"]:
        fail(409, "order_above_reservation", "La orden supera la reserva autorizada.")
    valid_delivery_date(data.expected_on)
    id = uuid4()
    run(db, """
        INSERT INTO purchase_orders(org_id,id,award_id,req_id,rfq_id,supplier_id,quote_id,reservation_id,
          budget_id,cost_center_id,currency,total,terms,expected_on,prepared_by)
        VALUES (:org,:id,:award,:req,:rfq,:supplier,:quote,:reservation,
          :budget,:center,:currency,:total,:terms,:expected,:actor)
    """, **actor.bindings(), id=id, award=data.award_id, req=source["req_id"], rfq=source["rfq_id"],
        supplier=source["supplier_id"], quote=source["quote_id"], reservation=source["reservation"],
        budget=source["budget_id"], center=source["cost_center_id"], currency=source["currency"],
        total=source["total"], terms=source["terms"], expected=data.expected_on)
    for line in source["lines"]:
        run(db, """
            INSERT INTO purchase_order_lines(org_id,order_id,position,description,quantity,unit,pricing,total)
            VALUES (:org,:id,:position,:description,:quantity,:unit,CAST(:pricing AS jsonb),:total)
        """, org=actor.org_id, id=id, position=line["position"], description=line["description"],
            quantity=Decimal(line["quantity"]), unit=line["unit"], pricing=packed(line), total=Decimal(line["total"]))
    audit(db, actor, "order.created", "purchase_order", id, new="DRAFT",
          metadata={"award_id": data.award_id, "rfq_id": source["rfq_id"], "quote_id": source["quote_id"]})
    return save_result(db, args, Mutation(id=id, state="DRAFT", version=1))


def require_offer_valid(valid_until: date):
    if valid_until < datetime.now(UTC).date():
        fail(409, "quotation_expired", "La revisión de oferta seleccionada venció.")


def valid_delivery_date(expected: date):
    today = datetime.now(UTC).date()
    if not today <= expected <= today + timedelta(days=730):
        fail(422, "invalid_delivery_date", "Elegí una fecha de entrega dentro de los próximos 730 días.")


@router.put("/{order_id}")
def edit_order(order_id: UUID, data: OrderEdit, db: DB, actor: Principal) -> Mutation:
    actor.require("order.write")
    order = find_order(db, actor.org_id, order_id, lock=True)
    require_state(order["state"], {"DRAFT"})
    checked_version(order["version"], data.version)
    valid_delivery_date(data.expected_on)
    version = run(db, """
        UPDATE purchase_orders SET expected_on=:date,updated_at=now(),version=version+1
        WHERE org_id=:org AND id=:id RETURNING version
    """, org=actor.org_id, id=order_id, date=data.expected_on).scalar_one()
    audit(db, actor, "order.updated", "purchase_order", order_id, "DRAFT", "DRAFT", metadata={"version": version})
    return Mutation(id=order_id, state="DRAFT", version=version)


def validate_source(db: DB, order):
    eligible_supplier(db, order["org_id"], order["supplier_id"])
    source = one(db, """
        SELECT q.valid_until,a.confirmed_by FROM quote_revisions q JOIN sourcing_awards a
            ON a.org_id=q.org_id AND a.quote_id=q.id
        WHERE q.org_id=:org AND q.id=:quote AND a.id=:award AND a.state='CONFIRMED' AND q.state='SELECTED'
    """, org=order["org_id"], quote=order["quote_id"], award=order["award_id"])
    if source is None:
        fail(409, "award_not_confirmed", "La orden requiere una adjudicación confirmada.")
    require_offer_valid(source["valid_until"])
    return source


def move_budget(db: DB, actor: Actor, order, kind: str, reserved_delta: Decimal, committed_delta: Decimal, reason: str):
    values = {"org": actor.org_id, "budget": order["budget_id"], "order": order["id"]}
    updated = run(db, """
        UPDATE budgets SET reserved=reserved+:rd+:cd,committed=committed+:cd,version=version+1
        WHERE org_id=:org AND id=:budget AND reserved+:rd+:cd BETWEEN 0 AND allocated
            AND committed+:cd BETWEEN 0 AND reserved+:rd+:cd RETURNING id
    """, **values, rd=reserved_delta, cd=committed_delta).scalar_one_or_none()
    if updated is None:
        fail(409, "insufficient_budget", "El movimiento supera los límites o el saldo del presupuesto.")
    run(db, """
        INSERT INTO budget_movements(org_id,id,order_id,budget_id,actor_id,kind,reserved_delta,committed_delta,reason,correlation_id)
        VALUES (:org,:id,:order,:budget,:actor,:kind,:rd,:cd,:reason,:correlation)
    """, **values, id=uuid4(), actor=actor.user_id, kind=kind, rd=reserved_delta, cd=committed_delta,
        reason=reason, correlation=actor.correlation)


def issue(db: DB, actor: Actor, order):
    source = validate_source(db, order)
    different(order["approved_by"], actor.user_id, "La emisión requiere una identidad distinta de quien aprobó la orden.")
    different(source["confirmed_by"], actor.user_id, "La emisión requiere una identidad distinta de quien confirmó la adjudicación.")
    valid_delivery_date(order["expected_on"])
    budget = one(db, """
        SELECT b.active,b.reserved-b.committed AS pending,r.amount
        FROM budgets b JOIN budget_reservations r ON b.org_id=r.org_id AND b.id=r.budget_id
        WHERE b.org_id=:org AND b.id=:budget AND r.id=:reservation FOR UPDATE OF b
    """, org=actor.org_id, budget=order["budget_id"], reservation=order["reservation_id"])
    if not budget or not budget["active"] or budget["pending"] < budget["amount"]:
        fail(409, "insufficient_budget", "La reserva no está disponible para convertirse.")
    if order["total"] > budget["amount"]:
        fail(409, "order_above_reservation", "La orden supera la reserva autorizada.")
    run(db, """
        INSERT INTO budget_commitments(org_id,order_id,budget_id,currency,original,held)
        VALUES (:org,:id,:budget,:currency,:amount,:amount)
    """, org=actor.org_id, id=order["id"], budget=order["budget_id"], currency=order["currency"], amount=order["total"])
    move_budget(db, actor, order, "CONVERSION", -budget["amount"], order["total"],
                "Conversión de la reserva y liberación de remanente de una compra completa.")
    audit(db, actor, "budget.converted", "purchase_order", order["id"], "RESERVED", "COMMITTED",
          metadata={"budget_id": order["budget_id"], "reserved": budget["amount"], "committed": order["total"]})


def compensate(db: DB, actor: Actor, order, reason: str) -> str:
    commitment = one(db, """
        SELECT held FROM budget_commitments WHERE org_id=:org AND order_id=:id
    """, org=actor.org_id, id=order["id"])
    if not commitment:
        fail(409, "commitment_unavailable", "La orden emitida requiere un compromiso registrado.")
    lines = lines_for(db, order)
    if not any(line["pending"] > 0 for line in lines):
        fail(409, "no_open_quantity", "La orden carece de cantidades pendientes para cancelar.")
    retained = sum((money(line["total"] * line["accepted"] / line["quantity"]) for line in lines), Decimal(0))
    release = commitment["held"] - retained
    run(db, """
        UPDATE purchase_order_lines SET cancelled=quantity-accepted WHERE org_id=:org AND order_id=:id
    """, org=actor.org_id, id=order["id"])
    run(db, "UPDATE budget_commitments SET held=:held WHERE org_id=:org AND order_id=:id",
        org=actor.org_id, id=order["id"], held=retained)
    move_budget(db, actor, order, "CANCELLATION", Decimal(0), -release, reason)
    audit(db, actor, "budget.compensated", "purchase_order", order["id"], "COMMITTED", "ADJUSTED",
          metadata={"released": release, "retained": retained, "reason": reason})
    return "CLOSED" if any(line["accepted"] > 0 for line in lines) else "CANCELLED"


@router.post("/{order_id}/lifecycle/{action}")
def change_order(order_id: UUID, action: Literal["submit", "approve", "issue", "cancel", "close"],
                 data: Command, db: DB, actor: Principal, idempotency_key: Key) -> Mutation:
    actor.require("order.approve" if action == "approve" else "order.write")
    item = find_order(db, actor.org_id, order_id, lock=True)
    args = idem_args(actor, "order." + action, order_id, idempotency_key, data)
    if cached := replay(db, args):
        return cached
    checked_version(item["version"], data.version)
    allowed, target = {
        "submit": ({"DRAFT"}, "PENDING_APPROVAL"), "approve": ({"PENDING_APPROVAL"}, "APPROVED"),
        "issue": ({"APPROVED"}, "ISSUED"), "cancel": (RECEIVABLE, "CANCELLED"),
        "close": ({"FULLY_RECEIVED"}, "CLOSED"),
    }[action]
    require_state(item["state"], allowed)
    if action == "approve":
        different(item["prepared_by"], actor.user_id, "Otra identidad debe aprobar la orden.")
        validate_source(db, item)
    if action == "issue":
        issue(db, actor, item)
    if action == "cancel":
        if not data.reason:
            fail(422, "reason_required", "Registrá el motivo de la compensación.")
        target = compensate(db, actor, item, data.reason)
    version = run(db, """
        UPDATE purchase_orders SET state=:target,version=version+1,updated_at=now(),
           approved_by=CASE WHEN :target='APPROVED' THEN :actor ELSE approved_by END,
           issued_by=CASE WHEN :target='ISSUED' THEN :actor ELSE issued_by END,
           issued_at=CASE WHEN :target='ISSUED' THEN clock_timestamp() ELSE issued_at END
        WHERE org_id=:org AND id=:id RETURNING version
    """, **actor.bindings(), id=order_id, target=target).scalar_one()
    audit(db, actor, "order." + action, "purchase_order", order_id, item["state"], target,
          metadata={"version": version, "reason": data.reason})
    return save_result(db, args, Mutation(id=order_id, state=target, version=version))


@portal_orders.post("/{order_id}/acknowledge")
def acknowledge(order_id: UUID, data: Command, db: DB, actor: SupplierPrincipal, idempotency_key: Key) -> Mutation:
    item = find_order(db, actor.org_id, order_id, lock=True, supplier=actor.supplier_id)
    args = idem_args(actor, "order.acknowledge", order_id, idempotency_key, data)
    if cached := replay(db, args):
        return cached
    checked_version(item["version"], data.version)
    require_state(item["state"], {"ISSUED"})
    version = run(db, """
        UPDATE purchase_orders SET state='ACKNOWLEDGED',version=version+1,updated_at=now()
        WHERE org_id=:org AND id=:id RETURNING version
    """, org=actor.org_id, id=order_id).scalar_one()
    audit(db, actor, "order.acknowledged", "purchase_order", order_id, "ISSUED", "ACKNOWLEDGED")
    return save_result(db, args, Mutation(id=order_id, state="ACKNOWLEDGED", version=version))
