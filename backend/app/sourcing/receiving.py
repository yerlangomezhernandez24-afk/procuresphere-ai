from decimal import Decimal
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter
from pydantic import Field, model_validator

from ..automation.events import RECEIPT_RECORDED, emit
from ..enterprise.auth import DB, APIModel, Principal
from ..enterprise.contracts import Version
from ..enterprise.core import audit, checked_version, fail, one, rows, run
from .common import (
    Key,
    Label,
    Mutation,
    Notes,
    Record,
    idem_args,
    public,
    replay,
    require_state,
    save_result,
)
from .orders import RECEIVABLE, find_order, lines_for
from .views import ReceiptDetail

router = APIRouter(prefix="/purchase-orders", tags=["receiving"])
Quantity = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=3)]


class ReceiptLine(APIModel):
    position: int = Field(ge=1, le=50)
    delivered: Quantity
    accepted: Quantity
    rejected: Quantity
    notes: Notes = ""

    @model_validator(mode="after")
    def balanced(self):
        if self.delivered <= 0 or self.accepted + self.rejected != self.delivered:
            raise ValueError("La entrega positiva debe igualar la suma aceptada y rechazada.")
        if self.rejected > 0 and not self.notes:
            raise ValueError("El rechazo requiere una observación.")
        return self


class ReceiptInput(APIModel):
    version: Version
    delivery_reference: Label
    notes: Notes = ""
    lines: list[ReceiptLine] = Field(min_length=1, max_length=50)


@router.get("/{order_id}/receipts/{receipt_id}", response_model=ReceiptDetail)
def get_receipt(order_id: UUID, receipt_id: UUID, db: DB, actor: Principal) -> Record:
    actor.require("procurement.read")
    return receipt_detail(db, actor.org_id, order_id, receipt_id)


def receipt_detail(db: DB, org: UUID, order_id: UUID, receipt_id: UUID) -> Record:
    args = {"org": org, "id": receipt_id, "order": order_id}
    receipt = one(db, """
        SELECT g.id,g.order_id,g.delivery_reference,g.notes,g.received_at,u.name AS receiver
        FROM goods_receipts g JOIN users u ON u.id=g.received_by
        WHERE g.org_id=:org AND g.id=:id AND g.order_id=:order
    """, **args)
    if not receipt:
        fail(404, "receipt_not_found", "No se encontró la recepción.")
    return public({"receipt": receipt, "lines": rows(db, """
        SELECT r.position,l.description,l.unit,r.delivered,r.accepted,r.rejected,r.notes
        FROM goods_receipt_lines r JOIN purchase_order_lines l
            ON r.org_id=l.org_id AND r.order_id=l.order_id AND r.position=l.position
        WHERE r.org_id=:org AND r.receipt_id=:id AND r.order_id=:order ORDER BY r.position
    """, **args)})


@router.post("/{order_id}/receipts", status_code=201)
def receive(order_id: UUID, data: ReceiptInput, db: DB, actor: Principal, idempotency_key: Key) -> Mutation:
    actor.require("receipt.write")
    item = find_order(db, actor.org_id, order_id, lock=True)
    args = idem_args(actor, "receipt.create", order_id, idempotency_key, data)
    if cached := replay(db, args):
        return cached
    require_state(item["state"], RECEIVABLE)
    records = {line["position"]: line for line in lines_for(db, item)}
    positions = {line.position for line in data.lines}
    if len(positions) != len(data.lines) or positions - records.keys():
        fail(422, "invalid_receipt_lines", "Usá posiciones únicas de la orden.")
    for line in data.lines:
        expected = records[line.position]
        if line.delivered > expected["pending"]:
            fail(409, "receipt_quantity_exceeded", "La entrega supera la cantidad pendiente de esa línea.",
                 position=line.position, pending=str(expected["pending"]))
        if expected["unit"] == "EACH" and any(n != n.to_integral_value() for n in (line.accepted, line.rejected)):
            fail(422, "fractional_unit", "Las unidades indivisibles requieren cantidades enteras.")
    checked_version(item["version"], data.version)
    if one(db, """
        SELECT id FROM goods_receipts WHERE org_id=:org AND order_id=:order AND delivery_reference=:ref
    """, org=actor.org_id, order=order_id, ref=data.delivery_reference):
        fail(409, "duplicate_receipt", "La referencia ya se registró para esta orden.")

    id = uuid4()
    run(db, """
        INSERT INTO goods_receipts(org_id,id,order_id,received_by,delivery_reference,notes)
        VALUES (:org,:id,:order,:actor,:ref,:notes)
    """, **actor.bindings(), id=id, order=order_id, ref=data.delivery_reference, notes=data.notes)
    for line in data.lines:
        values = {"org": actor.org_id, "id": id, "order": order_id, **line.model_dump()}
        run(db, """
            INSERT INTO goods_receipt_lines(org_id,receipt_id,order_id,position,delivered,accepted,rejected,notes)
            VALUES (:org,:id,:order,:position,:delivered,:accepted,:rejected,:notes)
        """, **values)
        run(db, """
            UPDATE purchase_order_lines SET accepted=accepted+:accepted,rejected=rejected+:rejected
            WHERE org_id=:org AND order_id=:order AND position=:position
        """, **values)
        records[line.position]["pending"] -= line.accepted
        records[line.position]["accepted"] += line.accepted

    target = item["state"]
    if not any(line["pending"] > 0 for line in records.values()):
        target = "FULLY_RECEIVED"
    elif any(line["accepted"] > 0 for line in records.values()):
        target = "PARTIALLY_RECEIVED"
    version = run(db, """
        UPDATE purchase_orders SET state=:state,version=version+1,updated_at=now()
        WHERE org_id=:org AND id=:id RETURNING version
    """, org=actor.org_id, id=order_id, state=target).scalar_one()
    audit(db, actor, "receipt.created", "purchase_order", order_id, item["state"], target,
          metadata={"receipt_id": id, "version": version, "delivery_reference": data.delivery_reference})
    emit(db, actor, RECEIPT_RECORDED, order_id, version)
    return save_result(db, args, Mutation(id=order_id, state=target, version=version, receipt_id=id))
