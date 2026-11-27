from contextlib import ExitStack
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_enterprise import isolated as isolated
from test_enterprise import postgres as postgres
from test_intelligence import AI, current, policy, promoted, start
from test_payables import detail, key, match, order_with, payload, validated
from test_sourcing import API, PACIFIC, error, expect

from app.intelligence import capabilities
from app.intelligence.worker import work_once
from app.main import Settings, create_app


@pytest.fixture
def lab_disabled(isolated, tmp_path):
    url, owner, credentials = isolated
    app = create_app(Settings(tmp_path / "unused.sqlite", postgres=url, legacy=False, automation=True, ai=False))
    with ExitStack() as stack:
        def new(alias, org=None):
            client = stack.enter_context(TestClient(app, base_url="http://localhost"))
            identity = expect(client.post(API + "/auth/login", json=credentials[alias], headers={"X-Procure-Login": "1"}))
            client.headers["X-CSRF-Token"] = identity["csrf_token"]
            if org:
                client.headers["X-Organization-ID"] = org
            return client

        yield new, app.state.enterprise, owner


def test_registry_and_evidence_without_runtime(lab_disabled, monkeypatch, tmp_path):
    new, service, owner = lab_disabled
    admin, ap, other, vendor = new("admin"), new("payables"), new("admin", PACIFIC), new("vendor_atlas")
    catalog = {item["id"]: item for item in expect(admin.get(AI + "/capabilities"))}
    assert catalog["enterprise"]["state"] == "DETERMINISTIC_AVAILABLE"
    assert len([item for item in catalog.values() if item["state"] == "GENERATIVE_NO_GO"]) == 7
    assert catalog["lab"]["permissions"] == ["ai.operate"]
    assert expect(ap.get(AI + "/runtime"))["status"] == "AI_RUNTIME_UNAVAILABLE"
    error(vendor.get(AI + "/capabilities"), 403, "forbidden")
    error(ap.get(AI + "/benchmark"), 403, "forbidden")
    expect(admin.get(AI + "/benchmark"))
    malformed = tmp_path / "benchmark.json"
    malformed.write_text('{"unsupported_field":true}', encoding="utf-8")
    with monkeypatch.context() as candidate:
        candidate.setattr(capabilities, "BENCHMARK_SUMMARY", malformed)
        assert expect(admin.get(AI + "/benchmark"))["state"] == "EVALUATION_INCOMPLETE"
        assert expect(admin.get(AI + "/capabilities"))
    policy(admin, "PH52-PRECISION", "Espectrómetro requiere una verificación semestral.")
    promoted(owner, expect(ap.get(API + "/auth/me"))["active_organization"], "policy")
    response = expect(start(ap, "policy", question="Espectrómetro", tag="phase52-model-off"), 202)
    forbidden = ap.post(AI + "/runs", headers=key(), json={
        "agent": "policy", "question": "Espectrómetro", "mode": "generative", "temperature": 0,
    })
    error(forbidden, 422, "invalid_input")
    assert work_once(service, "phase52-evidence")
    report = current(ap, response)
    assert report["state"] == "COMPLETED" and report["model"] is None and report["proposal"] is None
    assert report["result"]["model_evaluation"] == "GENERATIVE_NO_GO"
    assert report["result"]["outcome"] == "RETRIEVAL_AVAILABLE"
    assert report["result"]["origin"] == "DOMAIN_SUMMARY" and report["result"]["citations"]
    assert expect(start(ap, "policy", question="Espectrómetro", tag="phase52-model-off"), 202)["id"] == response["id"]
    error(other.get(AI + "/runs/" + response["id"]), 404, "ai_run_not_found")
    missing = expect(start(ap, "policy", question="Plan de hidroaviones"), 202)
    assert work_once(service, "phase52-evidence")
    assert current(ap, missing)["result"]["outcome"] == "POLICY_NOT_FOUND"
    with owner.connect() as db:
        assert db.execute(text("SELECT count(*) FROM ai_proposals")).scalar_one() == 0


def test_canonical_financial_dossier_without_runtime(lab_disabled):
    new, service, owner = lab_disabled
    ap, admin, foreign = new("payables"), new("admin"), new("admin", PACIFIC)
    order = order_with(new, quantity="30.250", first="28.125", unit="KG")
    _, invoice = validated(ap, payload(order, "PH52-DECIMAL-A", qty="30.250", price="103.00", unit="KG"))
    invoice = expect(match(ap, invoice))
    orig = detail(ap, invoice)
    initiated = expect(start(ap, "reconciliation", resource=invoice["id"]), 202)
    assert work_once(service, "phase52-evidence")
    checked = current(ap, initiated)
    assert checked["state"] == "COMPLETED" and checked["proposal"] is None
    result = checked["result"]
    facts = result["facts"]
    line = facts["lines"][0]
    assert line["missing"] == "2.125"
    assert Decimal(line["received"]) == Decimal("28.125")
    assert Decimal(line["invoice_total"]) == Decimal("3115.75")
    assert Decimal(line["expected_total"]) == Decimal("3025.00")
    assert {"PRICE_MISMATCH", "QUANTITY_MISMATCH"} <= set(facts["issue_codes"])
    assert facts["related"]["request_id"] and facts["related"]["supplier_version"] >= 1
    assert facts["document_id"] and result["citations"] and facts["receipts"][0]["id"]
    assert facts["matching_policy_applied"]["version"] == facts["matching_policy_current"]["version"] == 1
    assert orig == detail(ap, invoice)
    error(start(foreign, "reconciliation", resource=invoice["id"]), 404, "invoice_not_found")

    _, duplicate = validated(ap, payload(order, "PH52-DECIMAL-B", qty="30.250", price="103.00", unit="KG"))
    duplicate = expect(match(ap, duplicate))
    run = expect(start(ap, "reconciliation", resource=duplicate["id"]), 202)
    assert work_once(service, "phase52-evidence")
    assert "POSSIBLE_DUPLICATE" in current(ap, run)["result"]["facts"]["issue_codes"]
    revised = {"absolute": "4.00", "percentage": "1.10", "unit_price": "0.10", "rounding": "0.01",
               "reason": "Ensayo de vigencia de tolerancias."}
    expect(admin.post(API + "/matching-policy", headers=key(), json=revised), 201)
    assert current(ap, initiated)["result"]["outcome"] == "EVIDENCE_CHANGED"
    stale = expect(start(ap, "reconciliation", resource=invoice["id"]), 202)
    assert work_once(service, "phase52-evidence")
    snapshot = current(ap, stale)["result"]
    assert snapshot["outcome"] == "INSUFFICIENT" and snapshot["facts"]["matching_policy_current"]["version"] == 2

    draft = payload(order, "PH52-NO-DOC", qty="2", unit="KG")
    invoice_without_doc = expect(ap.post(API + "/invoices", json=draft, headers=key()), 201)
    absent = expect(start(ap, "reconciliation", resource=invoice_without_doc["id"]), 202)
    assert work_once(service, "phase52-evidence")
    assert current(ap, absent)["result"]["outcome"] == "DOCUMENT_UNAVAILABLE"
    with owner.connect() as db:
        assert db.execute(text("SELECT count(*) FROM ap_financial_decisions")).scalar_one() == 0
        assert db.execute(text("SELECT count(*) FROM ai_proposals")).scalar_one() == 0
