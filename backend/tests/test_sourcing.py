from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import text
from test_enterprise import (
    API,
    BUDGET,
    BUDGET_ID,
    NORTH,
    PACIFIC,
    REQ,
    created,
    move,
    purchase,
)
from test_enterprise import isolated as isolated
from test_enterprise import postgres as postgres
from test_enterprise import web as web

from app.enterprise.manage import sample_id

pytestmark = pytest.mark.usefixtures("postgres", "isolated", "web")
RFQS = API + "/rfqs"
ORDERS = API + "/purchase-orders"
PORTAL = API + "/supplier-portal"
LEDGER = API + "/procurement/commitments"
SUPPLIERS = API + "/suppliers"
ATLAS, BEACON, CEDAR, SUMMIT = (str(sample_id("supplier/vendor_" + name)) for name in
                                ("atlas", "beacon", "cedar", "pacific"))


def day(days=15):
    return (datetime.now(UTC).date() + timedelta(days=days)).isoformat()


def expect(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def error(response, status, code):
    assert expect(response, status)["detail"]["code"] == code


def command(client, path, record, key=None, **fields):
    return client.post(path, json={"version": record["version"], **fields},
                       headers={"Idempotency-Key": key or str(uuid4())})


def opened(new, vendors=None, *, budget="540.00", publish=True, quality=False, qty="10", unit="EACH"):
    requester, approver, buyer = (new(alias) for alias in ("requester", "approver", "procurement"))
    req = created(requester, purchase(budget, qty))
    submitted = expect(move(requester, req, "submit"))
    reviewed = expect(move(approver, submitted, "review"))
    expect(move(approver, reviewed, "approve", str(uuid4())))
    payload = {
        "req_id": req["id"],
        "description": "RFQ sintética de componentes",
        "category": "Infraestructura",
        "deadline": (datetime.now(UTC) + timedelta(days=2)).isoformat(),
        "suppliers": vendors or [ATLAS, BEACON, CEDAR],
        "requirements": [{"position": 1, "unit": unit, "details": "Embalaje individual"}],
        "weights": {"price": 60, "delivery": 20, "quality": 20} if quality else
                   {"price": 70, "delivery": 30, "quality": 0},
    }
    rfq = expect(buyer.post(RFQS, json=payload), 201)["rfq"]
    path = RFQS + "/" + rfq["id"]
    if publish:
        key = str(uuid4())
        result = expect(command(buyer, path + "/lifecycle/publish", rfq, key))
        assert expect(command(buyer, path + "/lifecycle/publish", rfq, key)) == result
        return req, result, payload
    return req, rfq, payload


def offer(vendor, rfq, amount="500.00", days=5, *, submit=True, **price):
    body = {"lines": [{"position": 1, "unit_cost": amount, **price}], "lead_days": days,
            "valid_until": day(), "terms": "Entrega en sede de pruebas", "comments": "Referencia sintética"}
    quote = expect(vendor.post(f"{PORTAL}/rfqs/{rfq['id']}/quotations", json=body), 201)
    if submit:
        key = str(uuid4())
        path = f"{PORTAL}/quotations/{quote['id']}/submit"
        result = expect(command(vendor, path, quote, key))
        assert expect(command(vendor, path, quote, key)) == result
    return quote, body


def evaluation(buyer, rfq):
    url = RFQS + "/" + rfq["id"]
    closed = expect(command(buyer, url + "/lifecycle/close", rfq))
    return expect(command(buyer, url + "/lifecycle/evaluate", closed))


def propose(buyer, rfq, selected, **fields):
    return command(buyer, f"{RFQS}/{rfq['id']}/awards", rfq, quote_id=selected["id"],
                   justification="Criterio verificable del caso sintético.", **fields)


def awarded(new, *, budget="540.00", price="500.00", qty="10", unit="EACH"):
    _, rfq, _ = opened(new, [ATLAS], budget=budget, qty=qty, unit=unit)
    buyer, vendor, reviewer = (new(alias) for alias in ("procurement", "vendor_atlas", "reviewer"))
    quote, _ = offer(vendor, rfq, price)
    ready = evaluation(buyer, rfq)
    proposal = expect(propose(buyer, ready, quote), 201)
    path = f"{RFQS}/{rfq['id']}/awards/{proposal['id']}/confirm"
    return expect(command(reviewer, path, proposal)), rfq


def order_for(new, award, *, approve=True):
    buyer, approver = new("procurement"), new("approver")
    result = expect(buyer.post(ORDERS, json={"award_id": award["id"], "expected_on": day(10)},
                               headers={"Idempotency-Key": str(uuid4())}), 201)
    path = f"{ORDERS}/{result['id']}/lifecycle/"
    submitted = expect(command(buyer, path + "submit", result))
    return expect(command(approver, path + "approve", submitted)) if approve else submitted


def issue(buyer, order, key=None):
    return command(buyer, f"{ORDERS}/{order['id']}/lifecycle/issue", order, key)


def receive(buyer, order, *, ref="SYN-01", accepted="6", rejected="0", delivered="6", key=None):
    return command(buyer, f"{ORDERS}/{order['id']}/receipts", order, key, delivery_reference=ref,
                   lines=[{"position": 1, "accepted": accepted, "rejected": rejected, "delivered": delivered,
                           "notes": "Empaque dañado en prueba" if rejected != "0" else ""}])


def balance(client):
    item = expect(client.get(f"{BUDGET}/{BUDGET_ID}"))
    return item["reserved"], item["committed"], item["available"]


def parallel(*jobs):
    barrier = Barrier(len(jobs) + 1)

    def run(job):
        barrier.wait(timeout=6)
        return job()

    with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = [pool.submit(run, job) for job in jobs]
        barrier.wait(timeout=6)
        return [future.result(timeout=20) for future in futures]


@contextmanager
def dual_role(new, alias, org=NORTH):
    who, admin = new(alias, org), new("admin", org)
    user = expect(who.get(API + "/auth/me"))
    roles = user["organizations"][0]["roles"]
    path = API + "/memberships/" + user["id"]
    expect(admin.put(path, json={"roles": sorted(set(roles) | {"approver", "procurement_officer"}), "active": True}))
    try:
        yield who
    finally:
        expect(admin.put(path, json={"roles": roles, "active": True}))


def test_supplier_portal_and_qualification(web):
    new, accounts = web
    buyer, reviewer, admin, vendor, pacific = (
        new(alias) for alias in ("procurement", "approver", "admin", "vendor_atlas", "vendor_pacific"))
    identity = expect(vendor.get(API + "/auth/me"))
    assert identity["principal_kind"] == "supplier" and identity["supplier_id"] == ATLAS
    assert identity["permissions"] == ["supplier.portal"] and identity["active_organization"] == NORTH
    assert expect(vendor.get(PORTAL + "/profile"))["id"] == ATLAS
    for internal in (SUPPLIERS, RFQS, ORDERS, BUDGET, REQ, LEDGER, API + "/workflows", API + "/audit-events"):
        error(vendor.get(internal), 403, "forbidden")
    error(buyer.get(PORTAL + "/profile"), 403, "forbidden")
    error(vendor.get(PORTAL + "/profile", headers={"X-Organization-ID": PACIFIC}), 403, "organization_forbidden")
    assert expect(pacific.get(PORTAL + "/profile"))["id"] == SUMMIT
    error(buyer.get(SUPPLIERS + "/" + SUMMIT), 404, "supplier_not_found")
    page = expect(buyer.get(SUPPLIERS, params={"limit": 1}))
    assert len(page["items"]) == 1 and page["next_offset"] == 1
    assert expect(buyer.get(SUPPLIERS, params={"q": "ATLAS-01", "state": "ACTIVE"}))["items"][0]["id"] == ATLAS
    suffix = uuid4().hex[:10]
    body = {"code": "QA-" + suffix.upper(), "legal_name": "Proveedor de prueba",
            "trade_name": "Homologación QA", "tax_id": "FICT-" + suffix, "country": "CR", "currency": "USD"}
    company = expect(buyer.post(SUPPLIERS, json=body), 201)
    path = f"{SUPPLIERS}/{company['id']}"
    pending = expect(command(buyer, path + "/lifecycle/submit", company))
    error(command(reviewer, path + "/lifecycle/qualify", pending, reason="Revisión independiente."),
          409, "qualification_required")
    enriched = expect(buyer.put(path, json={**body, "version": pending["version"],
                                           "documents": [{"title": "Constancia sintética", "kind": "REGISTRATION",
                                                          "reference": suffix}]}))
    with dual_role(new, "procurement") as author:
        error(command(author, path + "/lifecycle/qualify", enriched, reason="Autoevaluación."),
              403, "separation_of_duties")
    qualified = expect(command(reviewer, path + "/lifecycle/qualify", enriched, reason="Evidencia homologada."))
    assert qualified["state"] == "ACTIVE"
    error(command(buyer, path + "/lifecycle/block", qualified, reason="Rol insuficiente."), 403, "forbidden")
    blocked = expect(command(reviewer, path + "/lifecycle/block", qualified, reason="Control temporal."))
    assert blocked["state"] == "BLOCKED"
    archive = expect(command(reviewer, path + "/lifecycle/archive", blocked, reason="Cierre del caso sintético."))
    assert archive["state"] == "ARCHIVED"
    history = expect(buyer.get(path + "/history"))["items"]
    assert [item["version"] for item in history] == list(range(6, 0, -1))
    error(admin.post(path + "/accounts", json={**accounts["requester"], "name": "Identidad existente"}), 409, "account_unavailable")


def test_full_sourcing_and_confidentiality(web):
    new, _ = web
    req, rfq, _ = opened(new, quality=True)
    buyer, reviewer, order_approver, atlas, beacon, cedar, summit, auditor = (new(name) for name in (
        "procurement", "reviewer", "approver", "vendor_atlas", "vendor_beacon", "vendor_cedar", "vendor_pacific", "auditor"))
    path = f"{RFQS}/{rfq['id']}"
    requester = new("requester")
    with dual_role(new, "pacific_approver", PACIFIC) as outsider:
        error(command(outsider, path + "/lifecycle/close", rfq), 404, "rfq_not_found")
    assert expect(buyer.get(path))["rfq"]["request_number"] == req["number"]
    assert balance(buyer) == ("5400.00", "0.00", "4600.00")
    assert expect(atlas.get(f"{PORTAL}/rfqs/{rfq['id']}"))["submission_open"] is True
    assert not expect(summit.get(PORTAL + "/rfqs"))["items"]
    error(summit.get(f"{PORTAL}/rfqs/{rfq['id']}"), 404, "rfq_not_found")
    quote1, _ = offer(atlas, rfq, "505.00")
    quote2, _ = offer(atlas, rfq, "450.00", discount="10.00", tax="10.00", extra="50.00")
    competitors = [offer(beacon, rfq, "510.00", 3)[0], offer(cedar, rfq, "520.00", 10)[0]]
    assert quote2["previous_id"] == quote1["id"]
    assert quote2["total"] == "4510.00"
    assert quote2["lines"][0]["discount_amount"] == "450.00"
    assert quote2["lines"][0]["tax_amount"] == "410.00"
    assert expect(atlas.get(f"{PORTAL}/quotations/{quote1['id']}"))["state"] == "SUPERSEDED"
    for competitor in competitors:
        error(atlas.get(f"{PORTAL}/quotations/{competitor['id']}"), 404, "quotation_not_found")
    assert len(expect(atlas.get(f"{PORTAL}/rfqs/{rfq['id']}/quotations"))["items"]) == 2
    error(beacon.get(f"{PORTAL}/quotations/{quote2['id']}"), 404, "quotation_not_found")
    assert not expect(buyer.get(SUPPLIERS + "/" + ATLAS))["quotes"]
    error(buyer.post(path + "/comparison", json={}), 409, "invalid_state_transition")
    ready = evaluation(buyer, rfq)
    assert expect(atlas.get(f"{PORTAL}/rfqs/{rfq['id']}"))["submission_open"] is False
    without = expect(buyer.post(path + "/comparison", json={}))
    assert all(offer["exclusions"] == ["manual_score_missing"] for offer in without["offers"])
    quality = [{"quote_id": q["id"], "score": score, "evidence": "Rúbrica sintética de verificación."}
               for q, score in zip([quote2, *competitors], (100, 30, 60), strict=True)]
    table = expect(buyer.post(path + "/comparison", json={"quality": quality}))
    assert table == expect(buyer.post(path + "/comparison", json={"quality": quality}))
    first = table["offers"][0]
    assert first["id"] == quote2["id"] and first["score"] == "92.00"
    assert [item["contribution"] for item in first["components"]] == ["60.00", "12.00", "20.00"]
    proposal = expect(propose(buyer, ready, quote2, quality=quality), 201)
    confirm = path + f"/awards/{proposal['id']}/confirm"
    error(command(requester, confirm, proposal), 403, "forbidden")
    with dual_role(new, "procurement") as author:
        error(command(author, confirm, proposal), 403, "separation_of_duties")
    award = expect(command(reviewer, confirm, proposal))
    assert expect(buyer.post(path + "/comparison", json={})) == table
    draft = expect(buyer.post(ORDERS, json={"award_id": award["id"], "expected_on": day(10)},
                              headers={"Idempotency-Key": str(uuid4())}), 201)
    po = f"{ORDERS}/{draft['id']}"
    hidden = f"{PORTAL}/purchase-orders/{draft['id']}"
    error(atlas.get(hidden), 404, "order_not_found")
    pending = expect(command(buyer, po + "/lifecycle/submit", draft))
    with dual_role(new, "procurement") as author:
        error(command(author, po + "/lifecycle/approve", pending), 403, "separation_of_duties")
    approved = expect(command(order_approver, po + "/lifecycle/approve", pending))
    with dual_role(new, "approver") as own_approver:
        error(issue(own_approver, approved), 403, "separation_of_duties")
    with dual_role(new, "reviewer") as award_reviewer:
        error(issue(award_reviewer, approved), 403, "separation_of_duties")
    error(issue(requester, approved), 403, "forbidden")
    with dual_role(new, "pacific_approver", PACIFIC) as outsider:
        error(issue(outsider, approved), 404, "order_not_found")
    live = expect(issue(buyer, approved))
    assert balance(buyer) == ("0.00", "4510.00", "5490.00")
    external = expect(atlas.get(hidden))
    assert "commitment" not in external and "history" not in external and "org_id" not in external["order"]
    error(beacon.get(hidden), 404, "order_not_found")
    error(summit.get(hidden), 404, "order_not_found")
    error(new("admin", PACIFIC).get(po), 404, "order_not_found")
    acknowledged = expect(command(atlas, hidden + "/acknowledge", live))
    error(receive(requester, acknowledged), 403, "forbidden")
    error(receive(atlas, acknowledged), 403, "forbidden")
    key = str(uuid4())
    partial = expect(receive(buyer, acknowledged, accepted="4", rejected="2", key=key), 201)
    assert expect(receive(new("procurement"), acknowledged, accepted="4", rejected="2", key=key), 201) == partial
    error(receive(buyer, acknowledged, ref="SYN-DIFF", accepted="4", rejected="2", key=key), 409, "idempotency_conflict")
    assert partial["state"] == "PARTIALLY_RECEIVED"
    assert len(expect(buyer.get(po))["receipts"]) == 1
    line = expect(buyer.get(po))["lines"][0]
    assert (line["accepted"], line["rejected"], line["pending"]) == ("4.000", "2.000", "6.000")
    error(receive(buyer, partial, ref="OVER", accepted="7", delivered="7"), 409, "receipt_quantity_exceeded")
    last = expect(receive(buyer, partial, ref="SYN-02"), 201)
    assert last["state"] == "FULLY_RECEIVED"
    receipt = expect(buyer.get(po + "/receipts/" + partial["receipt_id"]))
    assert receipt["lines"][0]["rejected"] == "2.000" and receipt["receipt"]["delivery_reference"] == "SYN-01"
    assert expect(command(buyer, po + "/lifecycle/close", last))["state"] == "CLOSED"
    assert expect(buyer.get(API + "/procurement/dashboard"))["fulfilled_orders"] == 1
    events = expect(auditor.get(API + "/audit-events", params={"limit": 100}))["items"]
    actions = {event["action"] for event in events}
    assert {"rfq.publish", "award.confirm", "budget.converted", "receipt.created", "order.close"} <= actions
    receipt_events = [event for event in events if event["resource_id"] == draft["id"] and event["action"] == "receipt.created"]
    assert len(receipt_events) == 2
    assert {event["correlation_id"] for event in receipt_events} == {partial["correlation_id"], last["correlation_id"]}


def test_blocked_award_and_order_above_reservation(web):
    new, _ = web
    _, rfq, _ = opened(new, [ATLAS])
    buyer, reviewer, atlas = (new(alias) for alias in ("procurement", "reviewer", "vendor_atlas"))
    quote, _ = offer(atlas, rfq, "600.00")
    ready = evaluation(buyer, rfq)
    path = f"{SUPPLIERS}/{ATLAS}/lifecycle/"
    original = expect(buyer.get(SUPPLIERS + "/" + ATLAS))["supplier"]
    block = expect(command(reviewer, path + "block", original, reason="Validación de exclusión."))
    try:
        result = expect(buyer.post(f"{RFQS}/{rfq['id']}/comparison", json={}))
        assert result["offers"][0]["exclusions"] == ["supplier_not_eligible"]
        error(propose(buyer, ready, quote), 409, "supplier_not_eligible")
        assert not expect(buyer.get(ORDERS))["items"] and not expect(buyer.get(LEDGER))["items"]
    finally:
        expect(command(reviewer, path + "reactivate", block, reason="Fin de la prueba de exclusión."))
    proposal = expect(propose(buyer, ready, quote), 201)
    confirmed = expect(command(reviewer, f"{RFQS}/{rfq['id']}/awards/{proposal['id']}/confirm", proposal))
    error(buyer.post(ORDERS, json={"award_id": confirmed["id"], "expected_on": day(10)},
                     headers={"Idempotency-Key": str(uuid4())}), 409, "order_above_reservation")
    assert balance(buyer) == ("5400.00", "0.00", "4600.00")


def test_concurrency_a_awards(web):
    new, _ = web
    _, rfq, _ = opened(new, [ATLAS, BEACON])
    buyer, second, atlas, beacon = (new(alias) for alias in ("procurement", "procurement", "vendor_atlas", "vendor_beacon"))
    alternatives = [offer(atlas, rfq)[0], offer(beacon, rfq, "510.00")[0]]
    ready = evaluation(buyer, rfq)
    results = parallel(lambda: propose(buyer, ready, alternatives[0]), lambda: propose(second, ready, alternatives[1]))
    assert sorted(reply.status_code for reply in results) == [201, 409]
    error(next(reply for reply in results if reply.status_code == 409), 409, "duplicate_award")
    assert expect(buyer.get(RFQS + "/" + rfq["id"]))["award"]["state"] == "PROPOSED"


@pytest.mark.parametrize("same_key", [False, True], ids=["B-independent", "F-replay"])
def test_concurrency_b_issue_and_f_retry(web, isolated, same_key):
    new, _ = web
    award, _ = awarded(new, price="540.00" if same_key else "500.00")
    approved = order_for(new, award)
    a, b = new("procurement"), new("procurement")
    key = str(uuid4())
    both = parallel(lambda: issue(a, approved, key), lambda: issue(b, approved, key if same_key else None))
    assert sorted(reply.status_code for reply in both) == [200, 200 if same_key else 409]
    if same_key:
        first = expect(both[0])
        assert expect(both[1]) == first and first["correlation_id"]
        replacement = new("procurement")
        assert expect(issue(replacement, approved, key)) == first
        error(command(replacement, f"{ORDERS}/{approved['id']}/lifecycle/issue", approved, key,
                      reason="Petición diferente"), 409, "idempotency_conflict")
    else:
        error(next(result for result in both if result.status_code == 409), 409, "version_conflict")
    replayed = expect(a.get(LEDGER + "/" + approved["id"] + "/movements"))
    assert len(replayed) == 1 and replayed[0]["kind"] == "CONVERSION"
    assert balance(a) == (("0.00", "5400.00", "4600.00") if same_key else ("0.00", "5000.00", "5000.00"))
    _, engine, _ = isolated
    with engine.connect() as db:
        count = db.execute(text("""
            SELECT (SELECT count(*) FROM budget_commitments WHERE org_id=:org AND order_id=:id),
                   (SELECT count(*) FROM budget_movements WHERE org_id=:org AND order_id=:id),
                   (SELECT count(*) FROM audit_events WHERE org_id=:org AND resource_id=:id AND action='order.issue')
        """), {"org": NORTH, "id": approved["id"]}).one()
        assert count == (1, 1, 1)


def test_concurrency_c_receipt_quantities(web, isolated):
    new, _ = web
    award, _ = awarded(new)
    a, b = new("procurement"), new("procurement")
    order = expect(issue(a, order_for(new, award)))
    both = parallel(lambda: receive(a, order, ref="CAR-1"), lambda: receive(b, order, ref="CAR-2"))
    assert sorted(reply.status_code for reply in both) == [201, 409]
    persisted = expect(a.get(ORDERS + "/" + order["id"]))
    assert len(persisted["receipts"]) == 1 and persisted["lines"][0]["accepted"] == "6.000"
    assert persisted["lines"][0]["pending"] == "4.000"
    _, engine, _ = isolated
    with engine.connect() as db:
        stored = db.execute(text("""
            SELECT (SELECT count(*) FROM goods_receipts WHERE org_id=:org AND order_id=:id),
                   (SELECT sum(accepted) FROM goods_receipt_lines WHERE org_id=:org AND order_id=:id),
                   (SELECT count(*) FROM audit_events WHERE org_id=:org AND resource_id=:id AND action='receipt.created')
        """), {"org": NORTH, "id": order["id"]}).one()
        assert stored == (1, 6, 1)


def test_concurrency_d_shared_budget_conversion(web):
    new, _ = web
    first, _ = awarded(new, budget="540.00", price="500.00")
    second, _ = awarded(new, budget="450.00", price="430.00")
    a, b = new("procurement"), new("procurement")
    approved_a, approved_b = order_for(new, first), order_for(new, second)
    assert balance(a) == ("9900.00", "0.00", "100.00")
    results = parallel(lambda: issue(a, approved_a), lambda: issue(b, approved_b))
    assert [result.status_code for result in results] == [200, 200], [result.text for result in results]
    assert balance(a) == ("0.00", "9300.00", "700.00")
    assert len(expect(a.get(LEDGER))["items"]) == 2


def test_concurrency_e_receipt_and_compensation(web):
    new, _ = web
    award, _ = awarded(new)
    a, b = new("procurement"), new("procurement")
    order = expect(issue(a, order_for(new, award)))
    partial = expect(receive(a, order, accepted="4", delivered="4"), 201)
    cancel = f"{ORDERS}/{order['id']}/lifecycle/cancel"
    cancel_key = str(uuid4())
    reason = "Cancelación sintética de cantidades pendientes."
    cancelled, receipt = parallel(lambda: command(a, cancel, partial, cancel_key, reason=reason),
                                  lambda: receive(b, partial, ref="RACE-RECEIPT", accepted="3", delivered="3"))
    if cancelled.status_code == 409:
        error(cancelled, 409, "version_conflict")
        base = expect(receipt, 201)
        cancelled = command(a, cancel, base, cancel_key, reason=reason)
        retained, released = "3500.00", "6500.00"
    else:
        error(receipt, 409, "invalid_state_transition")
        base = partial
        retained, released = "2000.00", "8000.00"
    result = expect(cancelled)
    assert result["state"] == "CLOSED" and expect(command(a, cancel, base, cancel_key, reason=reason)) == result
    record = expect(a.get(ORDERS + "/" + order["id"]))
    assert record["lines"][0]["pending"] == "0.000"
    assert record["commitment"]["held"] == retained
    assert balance(a) == ("0.00", retained, released)
    assert [row["kind"] for row in expect(a.get(LEDGER + "/" + order["id"] + "/movements"))] == [
        "CONVERSION", "CANCELLATION"]


def test_concurrency_g_rollback_of_audit_failure(web, isolated):
    new, _ = web
    _, engine, _ = isolated
    award, _ = awarded(new)
    buyer = new("procurement")
    approved = order_for(new, award)
    key = str(uuid4())
    with engine.begin() as conn:
        conn.execute(text("""
          CREATE FUNCTION fail_issue_audit() RETURNS trigger LANGUAGE plpgsql AS $$
          BEGIN
            IF NEW.action='order.issue' THEN RAISE EXCEPTION 'synthetic test audit failure'; END IF;
            RETURN NEW;
          END;
          $$;
          CREATE TRIGGER fail_issue_audit BEFORE INSERT ON audit_events
            FOR EACH ROW EXECUTE FUNCTION fail_issue_audit()
        """))
    try:
        error(issue(buyer, approved, key), 503, "storage_unavailable")
        assert balance(buyer) == ("5400.00", "0.00", "4600.00")
        assert not expect(buyer.get(LEDGER))["items"]
        assert expect(buyer.get(ORDERS + "/" + approved["id"]))["order"]["state"] == "APPROVED"
        with engine.connect() as conn:
            for table in ("budget_movements", "procurement_idempotency", "audit_events"):
                where = {"budget_movements": "kind='CONVERSION'", "procurement_idempotency": "operation='order.issue'",
                         "audit_events": "action IN ('budget.converted','order.issue')"}[table]
                assert conn.execute(text(f"SELECT count(*) FROM {table} WHERE {where}")).scalar_one() == 0
    finally:
        with engine.begin() as conn:
            conn.execute(text("DROP TRIGGER fail_issue_audit ON audit_events; DROP FUNCTION fail_issue_audit()"))
    assert expect(issue(buyer, approved, key))["state"] == "ISSUED"


def test_concurrency_h_stale_draft_editor(web):
    new, _ = web
    _, draft, body = opened(new, [ATLAS], publish=False)
    a, b, vendor = new("procurement"), new("procurement"), new("vendor_atlas")
    body.pop("req_id")
    path = RFQS + "/" + draft["id"]
    assert not expect(vendor.get(PORTAL + "/rfqs"))["items"]
    error(vendor.get(f"{PORTAL}/rfqs/{draft['id']}"), 404, "rfq_not_found")
    jobs = [lambda: a.put(path, json={**body, "version": draft["version"], "description": "Edición uno"}),
            lambda: b.put(path, json={**body, "version": draft["version"], "description": "Edición dos"})]
    results = parallel(*jobs)
    assert sorted(result.status_code for result in results) == [200, 409]
    winner = next(result for result in results if result.status_code == 200).json()["rfq"]
    error(next(result for result in results if result.status_code == 409), 409, "version_conflict")
    assert expect(a.get(path))["rfq"]["description"] == winner["description"]
    expect(command(a, path + "/lifecycle/cancel", winner, reason="Retiro de borrador sin publicación."))
    assert not expect(vendor.get(PORTAL + "/rfqs"))["items"]
    error(vendor.get(f"{PORTAL}/rfqs/{draft['id']}"), 404, "rfq_not_found")
