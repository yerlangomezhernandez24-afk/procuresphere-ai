import json
from decimal import Decimal
from uuid import uuid4
from xml.etree import ElementTree as ET

from sqlalchemy import text
from test_enterprise import isolated as isolated
from test_enterprise import postgres as postgres
from test_enterprise import web as web
from test_sourcing import (
    API,
    ATLAS,
    NORTH,
    PACIFIC,
    awarded,
    balance,
    command,
    day,
    error,
    expect,
    issue,
    order_for,
    parallel,
    receive,
)

from app.payables.invoices import line_amounts, normalized
from app.payables.models import InvoiceLineInput
from app.payables.parsers import NAMESPACE, parse_document

DOCS = API + "/documents"
INVOICES = API + "/invoices"
CASES = API + "/invoice-exceptions"
PORTAL_DOCS = API + "/supplier-portal/invoice-documents"
PORTAL_INVOICES = API + "/supplier-portal/invoices"


def key(value=None):
    return {"Idempotency-Key": value or str(uuid4())}


def upload(client, source, name, header=None, *, supplier=ATLAS, endpoint=DOCS, **related):
    return client.post(endpoint, params={"name": name, **({"supplier_id": supplier} if supplier else {}), **related},
                       content=source, headers={"Content-Type": "application/octet-stream", **key(header)})


def payload(order, number, qty="10", price="100.00", *, tax="0", discount="0", unit="EACH"):
    line = {"item_code": "IT-01", "description": "Equipos verificados", "unit": unit,
            "quantity": qty, "unit_cost": price, "discount_rate": discount, "tax_rate": tax, "order_position": 1}
    base = (Decimal(qty) * Decimal(price)).quantize(Decimal(".01"))
    net = base - (base * Decimal(discount) / 100).quantize(Decimal(".01"))
    total = net + (net * Decimal(tax) / 100).quantize(Decimal(".01"))
    return {"order_id": order["id"], "invoice_number": number, "issued_on": day(0), "due_on": day(30),
            "currency": "USD", "reported_total": str(total), "lines": [line]}


def source(data, *, xml=False):
    formatted = {key: value for key, value in data.items() if key not in {"order_id", "document_id"}}
    if not xml:
        return json.dumps(formatted, separators=(",", ":")).encode()
    root = ET.Element(f"{{{NAMESPACE}}}Invoice")
    for name, value in formatted.items():
        element = ET.SubElement(root, f"{{{NAMESPACE}}}{name}")
        if name == "lines":
            for line in value:
                child = ET.SubElement(element, f"{{{NAMESPACE}}}line")
                for field, atom in line.items():
                    ET.SubElement(child, f"{{{NAMESPACE}}}{field}").text = str(atom)
        else:
            element.text = str(value)
    return ET.tostring(root, encoding="utf-8")


def material(payables, data, *, xml=False):
    created = expect(upload(payables, source(data, xml=xml), "original.xml" if xml else "original.json",
                            related_id=data["order_id"]), 201)
    result = expect(command(payables, f"{DOCS}/{created['id']}/extract", created))
    assert result["state"] == "EXTRACTED"
    return {**data, "document_id": created["id"]}


def draft(payables, data, *, xml=False):
    body = material(payables, data, xml=xml)
    return body, expect(payables.post(INVOICES, json=body, headers=key()), 201)


def validated(payables, data, *, xml=False):
    body, created = draft(payables, data, xml=xml)
    result = expect(command(payables, f"{INVOICES}/{created['id']}/validate", created,
                            reason="Confirmé las líneas y comparé la fuente."))
    return body, result


def order_with(new, *, quantity="10", first=None, unit="EACH"):
    award, _ = awarded(new, budget="120.00", price="100.00", qty=quantity, unit=unit)
    prep = new("procurement")
    order = expect(issue(prep, order_for(new, award)))
    receiver = new("receiving")
    if first is not None:
        order = expect(receive(receiver, order, accepted=first, delivered=first), 201)
    return order


def detail(client, invoice):
    return expect(client.get(f"{INVOICES}/{invoice['id']}"))


def match(client, invoice, header=None):
    return command(client, f"{INVOICES}/{invoice['id']}/match", invoice, header)


def decide(client, invoice, header=None, decision="APPROVED_FOR_SIMULATION"):
    return command(client, f"{INVOICES}/{invoice['id']}/financial-decision", invoice, header,
                   decision=decision, reason="Revisión independiente con evidencia.")
    

def test_document_rule_boundary_and_money():
    line = InvoiceLineInput(item_code="1", description="Prueba", unit="KG", quantity="1.235",
                            unit_cost="4.12", discount_rate="10", tax_rate="13", extra="0.20")
    assert line_amounts(line) == {"base": Decimal("5.09"), "discount": Decimal(".51"), "net": Decimal("4.78"),
                                  "tax": Decimal(".62"), "total": Decimal("5.40")}
    assert normalized("Ａb- 005") == "AB005"
    state, _, reviewed = parse_document("application/xml", b"<!DOCTYPE Invoice><Invoice />")
    assert state == "FAILED" and reviewed.issues == ["xml_declarations_forbidden"]


def test_partial_receipt_review_and_independent_simulation(web, isolated):
    new, _ = web
    order = order_with(new, quantity="30", first="28")
    payables, finance, receiver = new("payables"), new("finance"), new("receiving")
    starting_balance = balance(payables)
    body, valid = validated(payables, payload(order, "SYN-30", "30"), xml=True)
    original = expect(payables.get(DOCS + "/" + body["document_id"] + "/extraction"))
    assert original["result"]["payload"]["lines"][0]["quantity"] == "30"
    incomplete = expect(match(payables, valid))
    snapshot = detail(payables, incomplete)
    assert snapshot["current_match"]["status"] == "PARTIAL_MATCH"
    assert snapshot["current_match"]["result"]["lines"][0]["available"] == "28.000"
    assert snapshot["exceptions"][0]["code"] == "QUANTITY_MISMATCH"
    case = snapshot["exceptions"][0]
    path = f"{CASES}/{case['id']}/actions"
    owner = expect(payables.get(API + "/auth/me"))["id"]
    assigned = expect(command(payables, path, case, action="assign", owner_id=owner, reason="Inspección de la recepción."))
    waiting = expect(command(payables, path, assigned, action="request_information", reason="Solicitar el acta de entrega."))
    expect(receive(receiver, order, ref="FINAL", accepted="2", delivered="2"), 201)
    expect(command(payables, path, waiting, action="resolve", reason="Segunda recepción registrada."))
    ready = expect(match(payables, incomplete))
    assert detail(finance, ready)["current_match"]["status"] == "MATCHED"
    error(decide(payables, ready), 403, "forbidden")
    admin = new("admin", NORTH)
    member_url = API + "/memberships/" + owner
    expect(admin.put(member_url, json={"roles": ["payables_analyst", "financial_approver"], "active": True}))
    try:
        error(decide(payables, ready), 403, "separation_of_duties")
    finally:
        expect(admin.put(member_url, json={"roles": ["payables_analyst"], "active": True}))
    idem = str(uuid4())
    final = expect(decide(finance, ready, idem))
    assert expect(decide(finance, ready, idem)) == final
    assert final["state"] == "SIMULATED_READY"
    trail = expect(finance.get(f"{INVOICES}/{valid['id']}/trace", params={"limit": 100}))
    actions = {entry["action"] for entry in trail["items"]}
    assert {"requisition.approve", "order.issue", "receipt.created", "ap.document.extract",
            "ap.exception.resolve", "ap.invoice.decision"} <= actions
    assert detail(finance, final)["decisions"][0]["correlation_id"] == final["correlation_id"]
    error(payables.put(f"{INVOICES}/{final['id']}", json={**body, "version": final["version"], "reason": "Prueba cerrada."},
                       headers=key()), 409, "closed_invoice")
    assert balance(payables) == starting_balance
    _, engine, _ = isolated
    with engine.connect() as connection:
        assert connection.execute(text("SELECT sum(ap_allocated) FROM goods_receipt_lines")).scalar_one() == 30
        assert connection.execute(text("SELECT count(*) FROM ap_financial_decisions")).scalar_one() == 1


def test_duplicates_and_cross_scope(web, isolated):
    new, _ = web
    order = order_with(new)
    a, b = new("payables"), new("payables")
    input_data = payload(order, "D-001")
    body = source(input_data)
    attempts = parallel(lambda: upload(a, body, "first.json"), lambda: upload(b, body, "second.json"))
    assert sorted(item.status_code for item in attempts) == [201, 409]
    doc = next(item.json() for item in attempts if item.status_code == 201)
    altered = material(a, {**input_data, "invoice_number": "d001", "terms": "Revisión de demostración"})
    first = {**input_data, "document_id": doc["id"]}
    results = parallel(lambda: a.post(INVOICES, json=first, headers=key()), lambda: b.post(INVOICES, json=altered, headers=key()))
    assert sorted(item.status_code for item in results) == [201, 409]
    invoice = next(item.json() for item in results if item.status_code == 201)
    outsider, other_vendor, vendor = new("admin", PACIFIC), new("vendor_beacon"), new("vendor_atlas")
    error(outsider.get(f"{DOCS}/{doc['id']}/download"), 404, "document_not_found")
    error(outsider.get(f"{INVOICES}/{invoice['id']}"), 404, "invoice_not_found")
    error(other_vendor.get(f"{PORTAL_DOCS}/{doc['id']}/download"), 404, "document_not_found")
    error(other_vendor.get(f"{PORTAL_INVOICES}/{invoice['id']}"), 404, "invoice_not_found")
    assert expect(vendor.get(f"{PORTAL_DOCS}/{doc['id']}"))["sha256"]
    assert vendor.get(f"{PORTAL_DOCS}/{doc['id']}/download").content == body
    error(vendor.get(f"{INVOICES}/{invoice['id']}"), 403, "forbidden")
    _, engine, _ = isolated
    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM ap_invoices")).scalar_one() == 1


def test_allocation_race_and_stale_revisions(web, isolated):
    new, _ = web
    order = order_with(new, quantity="30", first="28")
    a, b = new("payables"), new("payables")
    body, first = validated(a, payload(order, "ALPHA-020", "20"))
    _, second = validated(b, payload(order, "OMEGA-010", "10"))
    ready, conflicted = parallel(lambda: match(a, first), lambda: match(b, second))
    assert sorted([ready.json()["state"], conflicted.json()["state"]]) == ["EXCEPTION_REQUIRED", "REVIEW_PENDING"]
    loser = next(item for item in (ready.json(), conflicted.json()) if item["state"] == "EXCEPTION_REQUIRED")
    row = detail(a, loser)["current_match"]["result"]["lines"][0]
    assert (row["available"], row["previously_invoiced"]) in (("8.000", "20.000"), ("18.000", "10.000"))
    winner = next(item for item in (ready.json(), conflicted.json()) if item["state"] == "REVIEW_PENDING")
    expect(receive(new("receiving"), order, ref="REMAINING", accepted="2", delivered="2"), 201)
    error(decide(new("finance"), winner), 409, "stale_reconciliation")
    if winner["id"] == first["id"]:
        after = expect(a.put(f"{INVOICES}/{winner['id']}", json={**body, "version": winner["version"], "reason": "Revisión humana."},
                             headers=key()))
        assert after["state"] == "DRAFT"
        assert detail(a, after)["current_match"] is None
        error(decide(new("finance"), winner), 409, "version_conflict")
    _, engine, _ = isolated
    with engine.connect() as connection:
        assert connection.execute(text("SELECT max(ap_allocated-accepted) FROM goods_receipt_lines")).scalar_one() <= 0


def test_versioned_tolerance_and_rejected_documents(web):
    new, _ = web
    order = order_with(new, first="10")
    ap, finance = new("payables"), new("finance")
    _, within = validated(ap, payload(order, "TOLERADO", "3", "100.10"))
    ready = expect(match(ap, within))
    assert detail(ap, ready)["current_match"]["status"] == "MATCHED_WITH_TOLERANCE"
    original = detail(ap, ready)["current_match"]["policy_version"]
    policy = expect(new("admin", NORTH).post(API + "/matching-policy", json={
        "absolute": "1.00", "percentage": "1.00", "unit_price": "0.02", "rounding": "0.01", "reason": "Política de ensayo."
    }, headers=key()), 201)
    assert policy["version"] == original + 1
    expect(decide(finance, ready))
    _, outside = validated(ap, payload(order, "EXCESIVO", "2", "100.03"))
    stopped = expect(match(ap, outside))
    assert detail(ap, stopped)["exceptions"][0]["code"] == "PRICE_MISMATCH"
    for name, data, issue_code in (("corrupt.pdf", b"%PDF-1.7\n", "malformed_pdf"),
                                    ("invalid.xml", b"<Invoice", "malformed_xml")):
        doc = expect(upload(ap, data, name), 201)
        assert expect(command(ap, f"{DOCS}/{doc['id']}/extract", doc))["state"] == "FAILED"
        assert expect(ap.get(f"{DOCS}/{doc['id']}/extraction"))["result"]["issues"] == [issue_code]
    error(upload(ap, b"{}" + b" " * 2_097_152, "large.json"), 413, "document_too_large")
    error(upload(ap, b"plain", "false.pdf"), 415, "invalid_document_type")


def test_financial_decision_race_and_return_controls(web, isolated):
    new, _ = web
    order = order_with(new, first="10")
    ap, finance_a, finance_b = new("payables"), new("finance"), new("finance")
    _, valid = validated(ap, payload(order, "DECISION-01", "6"))
    prepared = expect(match(ap, valid))
    attempts = parallel(lambda: decide(finance_a, prepared), lambda: decide(finance_b, prepared))
    assert sorted(item.status_code for item in attempts) == [200, 409]
    failed = next(item for item in attempts if item.status_code == 409)
    error(failed, 409, "version_conflict")
    assert len(detail(ap, prepared)["decisions"]) == 1
    _, engine, _ = isolated
    with engine.connect() as conn:
        assert conn.execute(text("SELECT sum(ap_allocated) FROM goods_receipt_lines")).scalar_one() == 6
        assert conn.execute(text("SELECT count(*) FROM audit_events WHERE action='ap.invoice.decision'")).scalar_one() == 1


def test_concurrent_edit_and_match_preserve_one_revision(web):
    new, _ = web
    order = order_with(new, first="10")
    a, b = new("payables"), new("payables")
    body, original = validated(a, payload(order, "EDIT-CASE", "8"), xml=True)
    attempts = parallel(lambda: match(a, original),
                        lambda: b.put(f"{INVOICES}/{original['id']}", json={**body, "version": original["version"],
                                     "reason": "Corrección con la fuente."}, headers=key()))
    assert sorted(item.status_code for item in attempts) == [200, 409]
    error(next(item for item in attempts if item.status_code == 409), 409, "version_conflict")
    current = detail(a, original)
    if current["invoice"]["status"] == "DRAFT":
        assert current["invoice"]["content_version"] == 2 and current["current_match"] is None
    else:
        assert current["current_match"]["invoice_revision"] == current["invoice"]["content_version"] == 1


def test_transaction_rollbacks_include_blob_and_allocations(web, isolated):
    new, _ = web
    order = order_with(new, first="10")
    ap = new("payables")
    _, valid = validated(ap, payload(order, "AP-ROLLBACK-01"))
    _, engine, _ = isolated
    with engine.begin() as conn:
        conn.execute(text("""
          CREATE FUNCTION ap_test_document_failure() RETURNS trigger LANGUAGE plpgsql AS
          $aptest$ BEGIN RAISE EXCEPTION 'fixture: document storage failure'; END; $aptest$;
          CREATE TRIGGER ap_test_document_failure BEFORE INSERT ON ap_documents
          FOR EACH ROW EXECUTE FUNCTION ap_test_document_failure();
          CREATE FUNCTION ap_test_audit_failure() RETURNS trigger LANGUAGE plpgsql AS $aptest$
          BEGIN
              IF NEW.action='ap.invoice.match' THEN RAISE EXCEPTION 'fixture: audit write failure'; END IF;
              RETURN NEW;
          END; $aptest$;
          CREATE TRIGGER ap_test_audit_failure BEFORE INSERT ON audit_events
          FOR EACH ROW EXECUTE FUNCTION ap_test_audit_failure();
        """))
    replay_key, document_key = str(uuid4()), str(uuid4())
    sample = b'{"invoice_number":"fixture-failure"}'
    try:
        error(upload(ap, sample, "rollback.json", document_key), 503, "storage_unavailable")
        error(match(ap, valid, replay_key), 503, "storage_unavailable")
        assert detail(ap, valid)["invoice"]["status"] == "VALIDATED"
        with engine.connect() as conn:
            values = conn.execute(text("""SELECT (SELECT count(*) FROM ap_documents),
                (SELECT count(*) FROM ap_match_runs),(SELECT count(*) FROM ap_receipt_allocations),
                (SELECT sum(ap_allocated) FROM goods_receipt_lines),
                (SELECT count(*) FROM procurement_idempotency WHERE operation='invoice.match')""")).one()
            assert values == (1, 0, 0, 0, 0)
    finally:
        with engine.begin() as conn:
            conn.execute(text("""DROP TRIGGER ap_test_document_failure ON ap_documents;
                 DROP TRIGGER ap_test_audit_failure ON audit_events;
                 DROP FUNCTION ap_test_document_failure(); DROP FUNCTION ap_test_audit_failure()"""))
    assert expect(upload(ap, sample, "rollback.json", document_key), 201)["state"] == "RECEIVED"
    assert expect(match(ap, valid, replay_key))["state"] == "REVIEW_PENDING"


def test_approximate_duplicate_requires_explainable_review(web):
    new, _ = web
    order = order_with(new, first="10")
    ap, finance = new("payables"), new("finance")
    _, alpha = validated(ap, payload(order, "SERIES-001", "2"))
    expect(match(ap, alpha))
    _, beta = validated(ap, payload(order, "SERIES-002", "2"))
    held = expect(match(ap, beta))
    discovered = detail(ap, held)["exceptions"][0]
    assert discovered["code"] == "POSSIBLE_DUPLICATE" and discovered["candidate_id"] == alpha["id"]
    assert discovered["evidence"]["signal"] == "same_amount_and_order"
    path = f"{CASES}/{discovered['id']}/actions"
    resolved = expect(command(ap, path, discovered, action="resolve", duplicate_confirmed=True,
                              reason="El proveedor confirmó una segunda presentación del mismo cobro."))
    blocked = expect(match(ap, held))
    assert detail(ap, blocked)["current_match"]["status"] == "BLOCKED"
    error(decide(finance, blocked), 409, "invalid_state_transition")
    assert resolved["state"] == "RESOLVED"

