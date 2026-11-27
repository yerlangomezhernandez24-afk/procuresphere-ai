from uuid import UUID

from fastapi import APIRouter

from ..enterprise.auth import DB, Principal
from ..enterprise.budgets import Limit, Offset
from ..enterprise.core import fail, one, rows
from .common import Page, Record, paged, public
from .views import ProcurementDashboard

router = APIRouter(prefix="/procurement", tags=["procurement dashboard and commitments"])


@router.get("/dashboard", response_model=ProcurementDashboard)
def dashboard(db: DB, actor: Principal) -> Record:
    actor.require("procurement.read")
    values = one(db, """
        SELECT
          (SELECT count(*) FROM suppliers WHERE org_id=:org AND state='ACTIVE') AS active_suppliers,
          (SELECT count(*) FROM suppliers WHERE org_id=:org AND state='PENDING_REVIEW') AS supplier_reviews,
          (SELECT count(*) FROM rfqs WHERE org_id=:org AND state='OPEN' AND deadline>now()) AS open_rfqs,
          (SELECT count(*) FROM rfqs WHERE org_id=:org AND state='OPEN' AND deadline BETWEEN now() AND now()+interval '7 days') AS due_rfqs,
          (SELECT count(*) FROM sourcing_awards WHERE org_id=:org AND state='PROPOSED') AS pending_awards,
          (SELECT count(*) FROM purchase_orders WHERE org_id=:org AND state IN ('ISSUED','ACKNOWLEDGED','PARTIALLY_RECEIVED')) AS open_orders,
          (SELECT count(*) FROM purchase_orders WHERE org_id=:org AND state='PARTIALLY_RECEIVED') AS partial_orders,
          (SELECT count(*) FROM purchase_orders p WHERE p.org_id=:org AND p.issued_at IS NOT NULL
             AND p.state IN ('FULLY_RECEIVED','CLOSED') AND NOT EXISTS (
               SELECT 1 FROM purchase_order_lines l WHERE l.org_id=p.org_id AND l.order_id=p.id
                 AND l.quantity>l.accepted)) AS fulfilled_orders,
          (SELECT count(*) FROM quote_revisions q JOIN rfqs r ON r.org_id=q.org_id AND r.id=q.rfq_id
             WHERE q.org_id=:org AND q.submitted_at IS NOT NULL AND r.state IN ('CLOSED','EVALUATING','AWARDED')) AS submitted_revisions
    """, org=actor.org_id)
    return public(values)


@router.get("/commitments")
def commitments(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0) -> Page:
    actor.require("commitment.read")
    return paged(rows(db, """
        SELECT c.order_id,c.budget_id,c.original,c.held,c.currency,p.number,p.state,s.trade_name AS supplier,
               b.allocated,b.reserved-b.committed AS pending_reservations,b.committed,b.allocated-b.reserved AS available
        FROM budget_commitments c JOIN purchase_orders p ON c.org_id=p.org_id AND c.order_id=p.id
        JOIN budgets b ON b.org_id=c.org_id AND b.id=c.budget_id
        JOIN suppliers s ON s.org_id=p.org_id AND s.id=p.supplier_id
        WHERE c.org_id=:org ORDER BY p.issued_at DESC,c.order_id LIMIT :limit OFFSET :offset
    """, org=actor.org_id, limit=limit+1, offset=offset), limit, offset)


@router.get("/commitments/{order_id}/movements")
def movements(order_id: UUID, db: DB, actor: Principal) -> list[Record]:
    actor.require("commitment.read")
    if not one(db, "SELECT order_id FROM budget_commitments WHERE org_id=:org AND order_id=:id",
               org=actor.org_id, id=order_id):
        fail(404, "commitment_not_found", "No se encontró el compromiso.")
    return public(rows(db, """
        SELECT id,kind,reserved_delta,committed_delta,reason,occurred_at,correlation_id FROM budget_movements
        WHERE org_id=:org AND order_id=:id ORDER BY occurred_at,id
    """, org=actor.org_id, id=order_id))
