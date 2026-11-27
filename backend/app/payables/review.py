from uuid import UUID, uuid4

from fastapi import APIRouter

from ..enterprise.auth import DB, Principal
from ..enterprise.budgets import Limit, Offset
from ..enterprise.core import audit, checked_version, fail, one, rows, run
from ..sourcing.common import (
    Key,
    Mutation,
    idem_args,
    packed,
    paged,
    public,
    replay,
    require_state,
    save_result,
)
from .documents import get_document
from .invoices import (
    CASE_COLUMNS,
    CASE_JOIN,
    FINAL,
    ORDER_STATES,
    activity,
    invoice_row,
    locked_invoice,
    read_match,
    release_allocations,
)
from .matching import APPROVABLE
from .models import Activity, ApDashboard, CaseCommand, CaseState, CaseView, DecisionInput, Page

router = APIRouter(tags=["Excepciones y revisión financiera"])


class TraceEvent(Activity):
    resource: str
    resource_id: UUID


@router.get("/invoice-exception-owners")
def owners(db: DB, actor: Principal) -> list[dict[str, str]]:
    actor.require("ap.exception")
    return public(rows(db, """SELECT u.id,u.name FROM memberships m JOIN users u ON u.id=m.user_id
      WHERE m.org_id=:org AND m.active AND u.active AND 'payables_analyst'=ANY(m.roles) ORDER BY u.name,u.id""",
                       org=actor.org_id))


@router.get("/invoice-exceptions", response_model=Page[CaseView])
def exceptions(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0, state: CaseState | None = None,
               owner_id: UUID | None = None, invoice_id: UUID | None = None):
    actor.require("ap.read")
    return paged(rows(db, f"""SELECT {CASE_COLUMNS} {CASE_JOIN} WHERE e.org_id=:org
       AND (CAST(:state AS text) IS NULL OR e.state=:state)
       AND (CAST(:invoice AS uuid) IS NULL OR e.invoice_id=:invoice)
       AND (CAST(:owner AS uuid) IS NULL OR e.owner_id=:owner)
       ORDER BY e.updated_at DESC,e.id LIMIT :limit OFFSET :offset""", org=actor.org_id, state=state,
                      owner=owner_id, invoice=invoice_id, limit=limit+1, offset=offset), limit, offset)


def case_row(db, actor, identifier, lock=False):
    result = one(db, "SELECT * FROM ap_exceptions WHERE org_id=:org AND id=:id" + (" FOR UPDATE" if lock else ""),
                 org=actor.org_id, id=identifier)
    if not result:
        fail(404, "exception_not_found", "No se encontró la excepción.")
    return result


@router.get("/invoice-exceptions/{case_id}", response_model=CaseView)
def case_detail(case_id: UUID, db: DB, actor: Principal):
    actor.require("ap.read")
    case_row(db, actor, case_id)
    return public(one(db, f"SELECT {CASE_COLUMNS} {CASE_JOIN} WHERE e.org_id=:org AND e.id=:id",
                      org=actor.org_id, id=case_id))


@router.get("/invoice-exceptions/{case_id}/activity", response_model=list[Activity])
def case_activity(case_id: UUID, db: DB, actor: Principal):
    actor.require("ap.read")
    case_row(db, actor, case_id)
    return public(activity(db, actor, "ap_exception", case_id))


@router.post("/invoice-exceptions/{case_id}/actions")
def case_action(case_id: UUID, data: CaseCommand, db: DB, actor: Principal, idempotency_key: Key) -> Mutation:
    actor.require("ap.exception")
    ref = case_row(db, actor, case_id)
    invoice, _ = locked_invoice(db, actor, ref["invoice_id"])
    current = case_row(db, actor, case_id, lock=True)
    args = idem_args(actor, "exception." + data.action, case_id, idempotency_key, data)
    if saved := replay(db, args):
        return saved
    checked_version(current["version"], data.version)
    if invoice["status"] in FINAL:
        fail(409, "closed_invoice", "Las excepciones de un expediente final quedan como evidencia.")
    before, owner = current["state"], current["owner_id"]
    targets = {"assign": "ASSIGNED", "review": "UNDER_REVIEW", "request_information": "WAITING_FOR_INFORMATION",
               "comment": before, "resolve": "RESOLVED", "reopen": "OPEN"}
    allowed = {
        "assign": {"OPEN", "ASSIGNED", "WAITING_FOR_INFORMATION", "UNDER_REVIEW"},
        "review": {"ASSIGNED", "WAITING_FOR_INFORMATION"},
        "request_information": {"ASSIGNED", "UNDER_REVIEW"},
        "comment": {"OPEN", "ASSIGNED", "UNDER_REVIEW", "WAITING_FOR_INFORMATION", "RESOLVED"},
        "resolve": {"OPEN", "ASSIGNED", "UNDER_REVIEW", "WAITING_FOR_INFORMATION"},
        "reopen": {"RESOLVED"},
    }
    require_state(before, allowed[data.action])
    if data.action == "assign":
        if not data.owner_id or not one(db, """SELECT m.user_id FROM memberships m JOIN users u ON u.id=m.user_id
                 WHERE m.org_id=:org AND m.user_id=:id AND m.active AND u.active
                   AND 'payables_analyst'=ANY(m.roles)""", org=actor.org_id, id=data.owner_id):
            fail(422, "invalid_exception_owner", "Seleccioná una cuenta activa de cuentas por pagar.")
        owner = data.owner_id
    elif data.owner_id:
        fail(422, "invalid_exception_owner", "El responsable solo cambia mediante asignación.")
    if data.evidence_id:
        document = get_document(db, actor, data.evidence_id)
        if document["kind"] != "EXCEPTION" or document["related_id"] != case_id:
            fail(422, "invalid_case_evidence", "El documento debe estar asociado a esta excepción.")
    evidence = dict(current["evidence"])
    if current["code"] == "POSSIBLE_DUPLICATE" and data.action == "resolve":
        evidence["duplicate_confirmed"] = data.duplicate_confirmed
    elif data.duplicate_confirmed:
        fail(422, "invalid_duplicate_decision", "La confirmación se aplica al resolver una coincidencia.")
    state, version = targets[data.action], data.version + 1
    run(db, """UPDATE ap_exceptions SET state=:state,owner_id=:owner,evidence=CAST(:evidence AS jsonb),
        version=:version,updated_at=clock_timestamp() WHERE org_id=:org AND id=:id""",
        org=actor.org_id, id=case_id, state=state, owner=owner, evidence=packed(evidence), version=version)
    audit(db, actor, "ap.exception." + data.action, "ap_exception", case_id, before, state,
          metadata={"invoice_id": ref["invoice_id"], "reason": data.reason, "evidence_id": data.evidence_id,
                    "version": version, "owner_id": owner, "duplicate_confirmed": data.duplicate_confirmed})
    return save_result(db, args, Mutation(id=case_id, version=version, state=state))


@router.post("/invoices/{invoice_id}/financial-decision")
def decide(invoice_id: UUID, data: DecisionInput, db: DB, actor: Principal, idempotency_key: Key) -> Mutation:
    actor.require("ap.decide")
    invoice, order = locked_invoice(db, actor, invoice_id)
    args = idem_args(actor, "invoice.decision", invoice_id, idempotency_key, data)
    if saved := replay(db, args):
        return saved
    checked_version(invoice["version"], data.version)
    require_state(invoice["status"], {"REVIEW_PENDING"})
    if one(db, """SELECT revision FROM ap_invoice_revisions
          WHERE org_id=:org AND invoice_id=:id AND actor_id=:actor LIMIT 1""",
           **actor.bindings(), id=invoice_id):
        fail(403, "separation_of_duties", "Otro usuario debe revisar una factura que registraste o modificaste.")
    matching = read_match(db, actor, invoice)
    if not matching or matching["invoice_revision"] != invoice["content_version"] or matching["order_version"] != order["version"]:
        fail(409, "stale_reconciliation", "La orden o la factura cambió. Repetí la conciliación.")
    if matching["status"] not in APPROVABLE or order["state"] not in ORDER_STATES:
        fail(409, "invalid_reconciliation", "La factura requiere una conciliación aprobable.")
    actor_match = one(db, "SELECT actor_id FROM ap_match_runs WHERE org_id=:org AND id=:id",
                      org=actor.org_id, id=matching["id"])
    if actor_match["actor_id"] == actor.user_id:
        fail(403, "separation_of_duties", "Otro usuario debe decidir sobre una conciliación que ejecutaste.")
    document = get_document(db, actor, invoice["document_id"], lock=True)
    if document["status"] != "VERIFIED" or document["version"] != matching["result"]["document_version"]:
        fail(409, "stale_reconciliation", "La fuente documental requiere una nueva revisión.")
    supplier = one(db, "SELECT state FROM suppliers WHERE org_id=:org AND id=:id FOR SHARE",
                   org=actor.org_id, id=invoice["supplier_id"])
    if supplier["state"] != "ACTIVE":
        fail(409, "unauthorized_supplier", "La revisión requiere un proveedor activo.")
    if one(db, """SELECT id FROM ap_exceptions WHERE org_id=:org AND invoice_id=:id
           AND (state<>'RESOLVED' OR evidence->>'duplicate_confirmed'='true') LIMIT 1""",
           org=actor.org_id, id=invoice_id):
        fail(409, "blocking_exceptions", "Resolvé las excepciones y repetí la conciliación.")
    target = "SIMULATED_READY" if data.decision == "APPROVED_FOR_SIMULATION" else data.decision
    if target != "SIMULATED_READY":
        release_allocations(db, actor, invoice_id)
    decision_id, version = uuid4(), data.version + 1
    run(db, """INSERT INTO ap_financial_decisions(org_id,id,invoice_id,match_id,actor_id,decision,reason,correlation_id)
               VALUES (:org,:decision_id,:id,:match,:actor,:decision,:reason,:corr)""",
        **actor.bindings(), decision_id=decision_id, id=invoice_id, match=matching["id"],
        decision=data.decision, reason=data.reason, corr=actor.correlation)
    run(db, """UPDATE ap_invoices SET status=:state,version=:version,updated_at=clock_timestamp()
               WHERE org_id=:org AND id=:id""", org=actor.org_id, id=invoice_id, state=target, version=version)
    audit(db, actor, "ap.invoice.decision", "ap_invoice", invoice_id, invoice["status"], target,
          metadata={"version": version, "decision_id": decision_id, "match_id": matching["id"],
                    "reason": data.reason, "payment_executed": False})
    return save_result(db, args, Mutation(id=invoice_id, version=version, state=target))


@router.get("/payables-dashboard", response_model=ApDashboard)
def dashboard(db: DB, actor: Principal):
    actor.require("ap.read")
    metrics = one(db, """SELECT count(*) AS received,
       count(*) FILTER(WHERE status NOT IN ('SIMULATED_READY','REJECTED')) AS pending,
       count(*) FILTER(WHERE status IN ('REVIEW_PENDING','SIMULATED_READY')) AS matched,
       count(*) FILTER(WHERE status='EXCEPTION_REQUIRED') AS blocked,
       count(*) FILTER(WHERE status='SIMULATED_READY') AS simulated,
       (SELECT count(*) FROM ap_exceptions WHERE org_id=:org AND state<>'RESOLVED') AS exceptions
       FROM ap_invoices WHERE org_id=:org""", org=actor.org_id)
    amounts = rows(db, """SELECT currency,sum(total) AS total,count(*) AS count FROM ap_invoices
       WHERE org_id=:org AND status<>'REJECTED' GROUP BY currency ORDER BY currency""", org=actor.org_id)
    aging = rows(db, """SELECT currency,
       CASE WHEN due_on>=CURRENT_DATE THEN 'CURRENT' WHEN due_on>=CURRENT_DATE-30 THEN '1_30'
         WHEN due_on>=CURRENT_DATE-60 THEN '31_60' ELSE '61_PLUS' END AS age,
       sum(total) AS total,count(*) AS count FROM ap_invoices WHERE org_id=:org
         AND status NOT IN ('SIMULATED_READY','REJECTED') GROUP BY currency,age ORDER BY currency,age""",
                 org=actor.org_id)
    return public({**metrics, "by_currency": amounts, "aging": aging})


@router.get("/invoices/{invoice_id}/trace", response_model=Page[TraceEvent])
def trace(invoice_id: UUID, db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0):
    actor.require("ap.read")
    invoice_row(db, actor, invoice_id)
    events = rows(db, """WITH related AS (
       SELECT i.org_id,i.id,i.document_id,o.id AS order_id,o.req_id,o.rfq_id,o.award_id,o.quote_id
       FROM ap_invoices i JOIN purchase_orders o ON o.org_id=i.org_id AND o.id=i.order_id
       WHERE i.org_id=:org AND i.id=:id
    ), paths AS (
       SELECT unnest(ARRAY[id,document_id,order_id,req_id,rfq_id,award_id,quote_id]) AS id FROM related
       UNION SELECT id FROM ap_exceptions WHERE org_id=:org AND invoice_id=:id
       UNION SELECT CAST(source->>'document_id' AS uuid) FROM ap_invoice_revisions WHERE org_id=:org AND invoice_id=:id
    ) SELECT a.id,a.action,a.resource,a.resource_id,u.name AS actor,a.metadata,a.correlation_id,a.occurred_at
      FROM audit_events a JOIN paths p ON p.id=a.resource_id
      JOIN users u ON u.id=COALESCE(a.actor_id,a.supplier_actor_id)
      WHERE a.org_id=:org ORDER BY a.occurred_at,a.id LIMIT :limit OFFSET :offset""",
                  org=actor.org_id, id=invoice_id, limit=limit+1, offset=offset)
    return paged(events, limit, offset)
