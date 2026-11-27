from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Query

from .auth import DB, Principal
from .contracts import BudgetInput, BudgetPage, BudgetUpdate, BudgetView, ReservationView
from .core import Actor, audit, checked_version, fail, one, rows, run

BUDGET_VIEW = """
  SELECT b.id, b.cost_center_id, c.code AS cost_center, b.currency, b.starts_on, b.ends_on,
         b.allocated, b.reserved-b.committed AS reserved, b.committed, b.allocated - b.reserved AS available, b.active, b.version
  FROM budgets b JOIN cost_centers c ON c.org_id=b.org_id AND c.id=b.cost_center_id
"""
RESERVATION_VIEW = """
  SELECT r.id,r.requisition_id,r.budget_id,r.currency,r.amount,r.created_at,
         CASE WHEN EXISTS (
           SELECT 1 FROM purchase_orders p JOIN budget_commitments c ON c.org_id=p.org_id AND c.order_id=p.id
           WHERE p.org_id=r.org_id AND p.reservation_id=r.id
         ) THEN 'CONVERTED' ELSE 'PENDING' END AS state
  FROM budget_reservations r
"""
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=2_147_483_647)]
router = APIRouter(tags=["budgets"])


def lock_center(db: DB, actor: Actor, center: UUID):
    if one(db, "SELECT id FROM cost_centers WHERE org_id=:org AND id=:id",
           org=actor.org_id, id=center) is None:
        fail(404, "cost_center_not_found", "No se encontró el centro de costo.")
    run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))",
        key=f"procuresphere:budget:{actor.org_id}:{center}")


def ensure_no_overlap(db: DB, actor: Actor, center: UUID, currency: str, start, end, budget_id: UUID):
    existing = one(db, """
        SELECT id FROM budgets
        WHERE org_id=:org AND cost_center_id=:center AND currency=:currency AND active
            AND starts_on<=:end AND ends_on>=:start AND id<>:id
        ORDER BY id LIMIT 1
    """, org=actor.org_id, center=center, currency=currency, start=start, end=end, id=budget_id)
    if existing is not None:
        fail(409, "budget_period_overlap", "Ya existe un presupuesto activo para ese período, centro y moneda.")


def budget_view(db: DB, org: UUID, budget_id: UUID) -> BudgetView:
    record = one(db, BUDGET_VIEW + " WHERE b.org_id=:org AND b.id=:id", org=org, id=budget_id)
    if record is None:
        fail(404, "budget_not_found", "No se encontró el presupuesto.")
    return BudgetView(**record)


def effective_budget(db: DB, org: UUID, center: UUID, currency: str, needed_on) -> BudgetView | None:
    record = one(db, BUDGET_VIEW + """
        WHERE b.org_id=:org AND b.cost_center_id=:center AND b.currency=:currency
          AND b.active AND :needed_on BETWEEN b.starts_on AND b.ends_on
    """, org=org, center=center, currency=currency, needed_on=needed_on)
    return BudgetView(**record) if record else None


@router.get("/budgets")
def list_budgets(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0) -> BudgetPage:
    actor.require("budget.read")
    budgets = rows(db, BUDGET_VIEW + """
        WHERE b.org_id=:org ORDER BY b.starts_on DESC, b.id LIMIT :limit OFFSET :offset
    """, org=actor.org_id, limit=limit + 1, offset=offset)
    return BudgetPage(items=budgets[:limit], next_offset=offset + limit if len(budgets) > limit else None)


@router.get("/budgets/{budget_id}")
def get_budget(budget_id: UUID, db: DB, actor: Principal) -> BudgetView:
    actor.require("budget.read")
    return budget_view(db, actor.org_id, budget_id)


@router.post("/budgets", status_code=201)
def create_budget(data: BudgetInput, db: DB, actor: Principal) -> BudgetView:
    actor.require("budget.write")
    lock_center(db, actor, data.cost_center_id)
    budget_id = uuid4()
    ensure_no_overlap(db, actor, data.cost_center_id, data.currency, data.starts_on, data.ends_on, budget_id)
    run(db, """
        INSERT INTO budgets (org_id,id,cost_center_id,currency,starts_on,ends_on,allocated)
        VALUES (:org,:id,:cost_center_id,:currency,:starts_on,:ends_on,:allocated)
    """, org=actor.org_id, id=budget_id, **data.model_dump())
    audit(db, actor, "budget.created", "budget", budget_id, new="ACTIVE")
    return budget_view(db, actor.org_id, budget_id)


@router.put("/budgets/{budget_id}")
def update_budget(budget_id: UUID, data: BudgetUpdate, db: DB, actor: Principal) -> BudgetView:
    actor.require("budget.write")
    current = budget_view(db, actor.org_id, budget_id)
    lock_center(db, actor, current.cost_center_id)
    record = one(db, "SELECT * FROM budgets WHERE org_id=:org AND id=:id FOR UPDATE",
                 org=actor.org_id, id=budget_id)
    checked_version(record["version"], data.version)
    if data.allocated < record["reserved"]:
        fail(409, "budget_below_reservations", "La asignación debe cubrir todas las reservas vigentes.")
    if data.active:
        ensure_no_overlap(db, actor, current.cost_center_id, current.currency,
                          current.starts_on, current.ends_on, budget_id)
    run(db, """
        UPDATE budgets SET allocated=:allocated, active=:active, version=version+1 WHERE org_id=:org AND id=:id
    """, org=actor.org_id, id=budget_id, allocated=data.allocated, active=data.active)
    audit(db, actor, "budget.updated", "budget", budget_id,
          "ACTIVE" if record["active"] else "CLOSED", "ACTIVE" if data.active else "CLOSED")
    return budget_view(db, actor.org_id, budget_id)


@router.get("/budget-reservations")
def list_reservations(db: DB, actor: Principal, budget_id: UUID,
                      limit: Limit = 40, offset: Offset = 0) -> list[ReservationView]:
    if not (actor.has("budget.write") or actor.has("request.read")):
        fail(403, "forbidden", "Tu rol no permite consultar las reservas del presupuesto.")
    budget_view(db, actor.org_id, budget_id)
    return rows(db, RESERVATION_VIEW + """
        WHERE org_id=:org AND budget_id=:id ORDER BY created_at DESC, id LIMIT :limit OFFSET :offset
    """, org=actor.org_id, id=budget_id, limit=limit, offset=offset)

