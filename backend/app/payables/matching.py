from decimal import Decimal
from uuid import UUID, uuid4

from fastapi import APIRouter

from ..enterprise.auth import DB, Principal
from ..enterprise.budgets import Limit, Offset
from ..enterprise.core import audit, checked_version, fail, one, rows, run
from ..sourcing.common import (
    Command,
    Key,
    Mutation,
    idem_args,
    money,
    packed,
    paged,
    public,
    replay,
    require_state,
    save_result,
)
from .documents import get_document
from .invoices import (
    ORDER_STATES,
    RUN_COLUMNS,
    invoice_lines,
    invoice_row,
    locked_invoice,
    release_allocations,
)
from .models import Difference, MatchedLine, MatchEvidence, MatchView, Page, PolicyInput, PolicyView

router = APIRouter(tags=["Conciliación"])
ZERO = Decimal(0)
DEFAULT = {"version": 1, "absolute": Decimal("5.00"), "percentage": Decimal("1.00"),
           "unit_price": Decimal("0.10"), "rounding": Decimal("0.01")}
APPROVABLE = {"MATCHED", "MATCHED_WITH_TOLERANCE"}


def policy(db, actor, persist=False):
    if persist:
        run(db, """INSERT INTO ap_policies(org_id,version,absolute,percentage,unit_price,rounding)
                   VALUES (:org,:version,:absolute,:percentage,:unit_price,:rounding)
                   ON CONFLICT DO NOTHING""", org=actor.org_id, **DEFAULT)
    return one(db, """SELECT version,absolute,percentage,unit_price,rounding FROM ap_policies
                      WHERE org_id=:org ORDER BY version DESC LIMIT 1""", org=actor.org_id) or DEFAULT


@router.get("/matching-policy", response_model=PolicyView)
def read_policy(db: DB, actor: Principal):
    actor.require("ap.read")
    return public(policy(db, actor))


@router.post("/matching-policy", status_code=201)
def create_policy(data: PolicyInput, db: DB, actor: Principal, idempotency_key: Key) -> Mutation:
    actor.require("ap.policy")
    run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:scope,0))", scope=f"ap-policy:{actor.org_id}")
    args = idem_args(actor, "invoice.policy", actor.org_id, idempotency_key, data)
    if saved := replay(db, args):
        return saved
    version = policy(db, actor, persist=True)["version"] + 1
    run(db, """INSERT INTO ap_policies(org_id,version,absolute,percentage,unit_price,rounding,created_by)
               VALUES (:org,:version,:absolute,:percentage,:unit_price,:rounding,:actor)""",
        **actor.bindings(), version=version, **data.model_dump(exclude={"reason"}))
    audit(db, actor, "ap.policy.create", "ap_policy", actor.org_id, new="ACTIVE",
          metadata={"version": version, "reason": data.reason})
    return save_result(db, args, Mutation(id=actor.org_id, version=version, state="ACTIVE"))


def compare_amounts(line, order_line, chosen):
    pricing = order_line["pricing"]
    qty = line["quantity"]
    unit_cost = Decimal(pricing["unit_cost"])
    discount_rate, tax_rate = (Decimal(pricing[key]) for key in ("discount", "tax"))
    extra = money(Decimal(pricing["extra"]) * qty / order_line["quantity"])
    base = money(qty * unit_cost)
    net = base - money(base * discount_rate / 100) + extra
    expected = net + money(net * tax_rate / 100)
    issues = []
    tolerated = []
    position = line["position"]
    if line["tax_rate"] != tax_rate:
        issues.append(Difference(code="TAX_MISMATCH", position=position, actual=str(line["tax_rate"]), expected=str(tax_rate)))
    if line["discount_rate"] != discount_rate:
        issues.append(Difference(code="DISCOUNT_MISMATCH", position=position,
                                 actual=str(line["discount_rate"]), expected=str(discount_rate)))
    delta = abs(line["total"] - expected)
    unit_delta = abs(line["unit_cost"] - unit_cost)
    allowed = min(chosen["absolute"], expected * chosen["percentage"] / 100)
    values = {"position": position, "actual": str(line["total"]), "expected": str(expected)}
    if unit_delta > chosen["unit_price"] or delta > max(chosen["rounding"], allowed):
        issues.append(Difference(code="PRICE_MISMATCH", **values))
    elif unit_delta or delta:
        tolerated.append(Difference(code="PRICE_TOLERANCE", **values))
    return expected, unit_cost, issues, tolerated


def duplicate_candidates(db, actor, invoice):
    return rows(db, """SELECT i.id,i.invoice_number,i.total,i.issued_on,
                CASE WHEN i.total=:total THEN 'same_amount_and_order' ELSE 'similar_number_and_order' END AS signal,
                e.state AS case_state,e.evidence AS prior_review
        FROM ap_invoices i LEFT JOIN ap_exceptions e ON e.org_id=i.org_id AND e.invoice_id=:id
            AND e.candidate_id=i.id AND e.code='POSSIBLE_DUPLICATE'
        WHERE i.org_id=:org AND i.id<>:id AND i.supplier_id=:supplier AND i.order_id=:order
          AND i.currency=:currency AND i.status<>'REJECTED' AND abs(i.issued_on-CAST(:date AS date))<=7
          AND (i.total=:total OR (length(:number)>=5 AND left(i.normalized_number,4)=left(:number,4)
              AND abs(length(i.normalized_number)-length(:number))<=1))
        ORDER BY i.issued_on DESC,i.id LIMIT 40""", org=actor.org_id, id=invoice["id"], supplier=invoice["supplier_id"],
                order=invoice["order_id"], currency=invoice["currency"], date=invoice["issued_on"],
                total=invoice["total"], number=invoice["normalized_number"])


def evaluate(db, actor, invoice, order, chosen):
    original = {line["position"]: line for line in rows(db, """SELECT position,quantity,accepted,cancelled,unit,pricing
      FROM purchase_order_lines WHERE org_id=:org AND order_id=:order""", org=actor.org_id, order=order["id"])}
    received = rows(db, """SELECT l.receipt_id,l.position,l.accepted,l.ap_allocated
      FROM goods_receipt_lines l JOIN goods_receipts r ON r.org_id=l.org_id AND r.id=l.receipt_id
      WHERE l.org_id=:org AND l.order_id=:order AND l.accepted>0 ORDER BY r.received_at,r.id""",
                    org=actor.org_id, order=order["id"])
    supplier = one(db, "SELECT state FROM suppliers WHERE org_id=:org AND id=:id FOR SHARE",
                   org=actor.org_id, id=invoice["supplier_id"])
    issues, tolerated, compared, proposal = [], [], [], []
    if order["state"] not in ORDER_STATES:
        issues.append(Difference(code="INVALID_PURCHASE_ORDER", actual=order["state"]))
    if supplier["state"] != "ACTIVE":
        issues.append(Difference(code="UNAUTHORIZED_SUPPLIER", actual=supplier["state"]))
    if invoice["currency"] != order["currency"]:
        issues.append(Difference(code="CURRENCY_MISMATCH", actual=invoice["currency"], expected=order["currency"]))
    if one(db, """SELECT id FROM ap_exceptions WHERE org_id=:org AND invoice_id=:id AND code='POSSIBLE_DUPLICATE'
               AND evidence->>'duplicate_confirmed'='true' LIMIT 1""", org=actor.org_id, id=invoice["id"]):
        issues.append(Difference(code="CONFIRMED_DUPLICATE"))

    for line in invoice_lines(db, actor, invoice):
        position = line["order_position"]
        ordered = original.get(position)
        deliveries = [receipt for receipt in received if receipt["position"] == position]
        accepted = sum((receipt["accepted"] for receipt in deliveries), ZERO)
        allocated = sum((receipt["ap_allocated"] for receipt in deliveries), ZERO)
        available = accepted - allocated
        expected, cost = None, None
        if not ordered:
            issues.append(Difference(code="UNMAPPED_INVOICE_LINE", position=line["position"]))
        else:
            if line["unit"] != ordered["unit"]:
                issues.append(Difference(code="UNIT_MISMATCH", position=line["position"],
                                         actual=line["unit"], expected=ordered["unit"]))
            if line["quantity"] > ordered["quantity"] - ordered["cancelled"] or line["quantity"] > available:
                issues.append(Difference(code="QUANTITY_MISMATCH" if accepted else "MISSING_RECEIPT",
                                         position=line["position"], actual=str(line["quantity"]), expected=str(available)))
            expected, cost, failures, allowances = compare_amounts(line, ordered, chosen)
            issues.extend(failures)
            tolerated.extend(allowances)
        matched_receipts = []
        pending = line["quantity"]
        for entry in deliveries:
            quantity = min(pending, entry["accepted"] - entry["ap_allocated"])
            if quantity > ZERO:
                proposal.append((line["position"], position, entry["receipt_id"], quantity))
                matched_receipts.append(entry["receipt_id"])
                pending -= quantity
            if pending == ZERO:
                break
        compared.append(MatchedLine(position=line["position"], order_position=position,
                                    ordered=ordered["quantity"] if ordered else ZERO, received=accepted,
                                    previously_invoiced=allocated, available=available, invoiced=line["quantity"],
                                    unit=line["unit"], expected_total=expected, invoice_total=line["total"],
                                    expected_unit_cost=cost, invoice_unit_cost=line["unit_cost"], receipt_ids=matched_receipts))
    return compared, issues, tolerated, proposal


def case_record(db, actor, invoice, match_id, code, position, evidence, candidate=None):
    before = one(db, """SELECT id,state FROM ap_exceptions WHERE org_id=:org AND invoice_id=:id AND code=:code
           AND invoice_position=:position AND candidate_id IS NOT DISTINCT FROM CAST(:candidate AS uuid)""",
                 org=actor.org_id, id=invoice["id"], code=code, position=position, candidate=candidate)
    if before and candidate:
        return
    case_id = before["id"] if before else uuid4()
    run(db, """INSERT INTO ap_exceptions(org_id,id,invoice_id,match_id,code,invoice_position,candidate_id,severity,evidence)
       VALUES (:org,:case,:id,:match,:code,:position,:candidate,:severity,CAST(:evidence AS jsonb))
       ON CONFLICT (org_id,invoice_id,code,invoice_position,candidate_id) DO UPDATE SET
          match_id=EXCLUDED.match_id,evidence=EXCLUDED.evidence,
          state=CASE WHEN ap_exceptions.state='RESOLVED' THEN 'OPEN' ELSE ap_exceptions.state END,
          version=ap_exceptions.version+1,updated_at=clock_timestamp()""",
        org=actor.org_id, case=case_id, id=invoice["id"], match=match_id, code=code, position=position,
        candidate=candidate, severity="NORMAL" if candidate else "HIGH", evidence=packed(evidence))
    audit(db, actor, "ap.exception.detect", "ap_exception", case_id, before["state"] if before else None,
          "OPEN" if not before or before["state"] == "RESOLVED" else before["state"],
          metadata={"invoice_id": invoice["id"], "match_id": match_id, "code": code})


def allocate(db, actor, invoice, match_id, proposal):
    for line, position, receipt, quantity in proposal:
        values = {**actor.bindings(), "line": line, "position": position, "receipt": receipt,
                  "order": invoice["order_id"], "quantity": quantity}
        changed = one(db, """UPDATE goods_receipt_lines SET ap_allocated=ap_allocated+:quantity
                        WHERE org_id=:org AND receipt_id=:receipt AND order_id=:order AND position=:position
                          AND ap_allocated+:quantity<=accepted RETURNING position""", **values)
        if not changed:
            fail(409, "receipt_capacity_changed", "La recepción cambió mientras se asignaban cantidades.")
        run(db, """INSERT INTO ap_receipt_allocations(org_id,id,match_id,invoice_id,invoice_revision,
            invoice_position,order_id,order_position,receipt_id,quantity)
            VALUES (:org,:allocation,:match,:id,:revision,:line,:order,:position,:receipt,:quantity)""",
            **values, allocation=uuid4(), match=match_id, id=invoice["id"], revision=invoice["content_version"])


@router.post("/invoices/{invoice_id}/match")
def match(invoice_id: UUID, data: Command, db: DB, actor: Principal, idempotency_key: Key) -> Mutation:
    actor.require("ap.match")
    invoice, order = locked_invoice(db, actor, invoice_id)
    args = idem_args(actor, "invoice.match", invoice_id, idempotency_key, data)
    if saved := replay(db, args):
        return saved
    checked_version(invoice["version"], data.version)
    require_state(invoice["status"], {"VALIDATED", "EXCEPTION_REQUIRED", "REVIEW_PENDING"})
    document = get_document(db, actor, invoice["document_id"], lock=True)
    if document["status"] != "VERIFIED":
        fail(409, "invoice_document_invalid", "Validá el documento antes de conciliar.")
    chosen = policy(db, actor, persist=True)
    release_allocations(db, actor, invoice_id)
    compared, issues, tolerated, proposal = evaluate(db, actor, invoice, order, chosen)
    candidate_rows = duplicate_candidates(db, actor, invoice)
    candidates = [entry for entry in candidate_rows if entry["case_state"] != "RESOLVED"]
    codes = {entry.code for entry in issues}
    if codes & {"INVALID_PURCHASE_ORDER", "UNAUTHORIZED_SUPPLIER", "CURRENCY_MISMATCH", "CONFIRMED_DUPLICATE"}:
        state = "BLOCKED"
    elif codes & {"QUANTITY_MISMATCH", "MISSING_RECEIPT"} and proposal:
        state = "PARTIAL_MATCH"
    elif issues or candidates:
        state = "EXCEPTION_REQUIRED"
    else:
        state = "MATCHED_WITH_TOLERANCE" if tolerated else "MATCHED"
    evidence_issues = issues + [Difference(code="POSSIBLE_DUPLICATE", actual=str(candidate["id"])) for candidate in candidates]
    evidence = MatchEvidence(engine="line-receipt-fifo-v1", order_id=order["id"], document_id=document["id"],
                             document_version=document["version"], policy=PolicyView.model_validate(dict(chosen)),
                             lines=compared, issues=evidence_issues, tolerated=tolerated)
    match_id, version = uuid4(), data.version + 1
    run(db, """INSERT INTO ap_match_runs(org_id,id,invoice_id,invoice_revision,order_version,policy_version,
       status,result,actor_id,correlation_id) VALUES (:org,:match,:id,:revision,:order,:policy,:status,CAST(:result AS jsonb),:actor,:corr)""",
        **actor.bindings(), match=match_id, id=invoice_id, revision=invoice["content_version"], order=order["version"],
        policy=chosen["version"], status=state, result=packed(evidence.model_dump()), corr=actor.correlation)
    for issue in issues:
        case_record(db, actor, invoice, match_id, issue.code, issue.position, issue.model_dump())
    for candidate in candidates:
        case_record(db, actor, invoice, match_id, "POSSIBLE_DUPLICATE", 0,
                    {key: candidate[key] for key in ("signal", "invoice_number", "total", "issued_on")},
                    candidate=candidate["id"])
    current_cases = {(issue.code, issue.position) for issue in issues}
    for prior in rows(db, """SELECT id,state,code,invoice_position FROM ap_exceptions
           WHERE org_id=:org AND invoice_id=:id AND state<>'RESOLVED' AND candidate_id IS NULL""",
                      org=actor.org_id, id=invoice_id):
        if (prior["code"], prior["invoice_position"]) not in current_cases:
            run(db, """UPDATE ap_exceptions SET state='RESOLVED',version=version+1,updated_at=clock_timestamp()
                   WHERE org_id=:org AND id=:id""", org=actor.org_id, id=prior["id"])
            audit(db, actor, "ap.exception.reconciled", "ap_exception", prior["id"], prior["state"], "RESOLVED",
                  metadata={"invoice_id": invoice_id, "match_id": match_id})
    if state in APPROVABLE:
        allocate(db, actor, invoice, match_id, proposal)
    target = "REVIEW_PENDING" if state in APPROVABLE else "EXCEPTION_REQUIRED"
    run(db, """UPDATE ap_invoices SET status=:status,version=:version,current_run_id=:match,updated_at=clock_timestamp()
               WHERE org_id=:org AND id=:id""", org=actor.org_id, id=invoice_id, match=match_id,
        version=version, status=target)
    audit(db, actor, "ap.invoice.match", "ap_invoice", invoice_id, invoice["status"], target,
          metadata={"version": version, "match_id": match_id, "policy_version": chosen["version"],
                    "outcome": state, "allocations": len(proposal) if state in APPROVABLE else 0})
    return save_result(db, args, Mutation(id=invoice_id, version=version, state=target))


@router.get("/invoices/{invoice_id}/matches", response_model=Page[MatchView])
def history(invoice_id: UUID, db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0):
    actor.require("ap.read")
    invoice_row(db, actor, invoice_id)
    return paged(rows(db, f"""SELECT {RUN_COLUMNS} FROM ap_match_runs WHERE org_id=:org AND invoice_id=:id
           ORDER BY created_at DESC,id LIMIT :limit OFFSET :offset""",
                      org=actor.org_id, id=invoice_id, limit=limit+1, offset=offset), limit, offset)
