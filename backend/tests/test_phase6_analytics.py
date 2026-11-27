import csv
import hashlib
import io
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event

import pytest
from sqlalchemy import text
from test_enterprise import isolated as isolated
from test_enterprise import postgres as postgres
from test_intelligence import intelligence as intelligence
from test_payables import key, match, order_with, payload, validated
from test_sourcing import API, PACIFIC, error, expect, receive

from app.analytics import decisions, extract, metrics, process
from app.analytics.contracts import ScenarioInput
from app.intelligence.capabilities import GENERATION_BLOCKED

BASE = API + "/analytics"
DAY = datetime.now(UTC).date().isoformat()
STAGE = "a67a9f83-5c5d-4408-a0cc-57f550144fcb"


def post(client, route, body, token=None):
    return client.post(BASE + route, json=body, headers=key(token))


def captured(client, **filters):
    return expect(post(client, "/snapshots", {"start": DAY, "end": DAY, **filters}), 201)


def result(client, item, path):
    return expect(client.get(BASE + "/snapshots/" + item["id"] + path))["result"]


def financial_state(owner):
    with owner.connect() as db:
        return [db.execute(text(f"SELECT md5(COALESCE(string_agg(to_jsonb(t)::text,'|' ORDER BY to_jsonb(t)::text),'')) FROM {table} t"))
                .scalar_one() for table in ("budgets", "purchase_orders", "goods_receipts", "ap_invoices", "budget_commitments")]


def test_postgresql_snapshot_and_business_oracles(intelligence):
    new, _, owner = intelligence
    admin, ap, auditor, foreign = (new("admin"), new("payables"), new("auditor"), new("admin", PACIFIC))
    vendor = new("vendor_atlas")
    order = order_with(new, quantity="30", first="28")
    _, invoice = validated(ap, payload(order, "PH6-ORACLE-30", qty="30"))
    invoice = expect(match(ap, invoice))
    initial = captured(admin, currency="USD")
    assert initial["counts"]["orders"] == 1
    assert initial["counts"]["receipts"] == 1
    raw = result(admin, initial, "/overview")
    assert raw["orders_issued"] == raw["receipt_pending"] == raw["receipt_partial"] == raw["invoices"] == 1
    assert raw["receipt_complete"] == 0
    assert raw["initial_match"] == {"value": 0, "numerator": 0, "denominator": 1}
    spend = result(admin, initial, "/spend")
    assert spend["order_totals"] == [{"currency": "USD", "total": "3000.00", "held": "3000.00"}]
    assert spend["budget_rows"][0]["available"] == str(
        metrics.Decimal(spend["budget_rows"][0]["allocated"]) -
        metrics.Decimal(spend["budget_rows"][0]["reserved"]) -
        metrics.Decimal(spend["budget_rows"][0]["committed"])
    )
    assert result(admin, initial, "/suppliers")["rows"][0]["partial"] == 1
    current = expect(receive(new("receiving"), order, ref="PH6-PART2", accepted="2", delivered="2"), 201)
    before = financial_state(owner)
    final = captured(admin)
    assert final["counts"]["receipts"] == 2
    assert result(admin, initial, "/overview")["receipt_pending"] == 1
    assert result(admin, final, "/overview")["receipt_pending"] == 0
    assert result(admin, final, "/overview")["receipt_complete"] == 1
    trace = expect(admin.get(BASE + "/snapshots/" + final["id"] + "/events?limit=100"))["items"]
    assert Counter(e["activity"] for e in trace)["receipt.partial"] == 1
    assert Counter(e["activity"] for e in trace)["receipt.complete"] == 1
    graph = result(admin, final, "/process?perspective=order")
    assert graph["cases"] == graph["complete"] == 1
    assert any(row["from"] == "receipt.partial" and row["to"] == "receipt.complete" for row in graph["edges"])
    lineage = result(auditor, final, f"/lineage/order/{current['id']}")
    assert lineage["digest"] == final["digest"] and lineage["record"]["number"]
    filtered = captured(admin, category="categoría de otra población")
    assert filtered["counts"]["orders"] == 0 and filtered["counts"]["budgets"] > 0
    assert result(admin, filtered, "/overview")["initial_match"]["value"] is None
    assert financial_state(owner) == before

    for suffix in ("", "/overview", "/events", "/quality", "/process", "/cases", "/recommendations", "/sla", "/scenarios", f"/lineage/order/{order['id']}"):
        error(foreign.get(BASE + "/snapshots/" + final["id"] + suffix), 404, "analytics_snapshot_not_found")
    error(vendor.get(BASE + "/metrics"), 403, "forbidden")
    error(post(auditor, "/snapshots", {"start": DAY, "end": DAY}), 403, "forbidden")
    error(post(admin, "/snapshots", {"start": "2020-01-01", "end": DAY}), 422, "invalid_input")
    assert {row["state"] for row in expect(admin.get(API + "/ai/capabilities"))
            if row["id"].startswith("generation.")} == {GENERATION_BLOCKED}

    scenario = {"name": "Incremento 15%", "snapshot_id": final["id"], "currency": "USD",
                "order_id": order["id"], "price_percent": "15", "received_percent": "80", "delay_minutes": 120}
    saved = expect(post(admin, "/scenarios", scenario, "phase6-scenario-replay"), 201)
    assert saved["result"]["alternative_cost"] == "3450.00"
    assert saved["result"]["available_delta"] == "-450.00"
    assert expect(post(admin, "/scenarios", scenario, "phase6-scenario-replay"), 201) == saved
    error(post(admin, "/scenarios", {**scenario, "price_percent": "16"}, "phase6-scenario-replay"), 409, "idempotency_conflict")
    error(post(foreign, "/scenarios", scenario), 404, "analytics_snapshot_not_found")
    assert financial_state(owner) == before
    for fmt in ("json", "csv"):
        args = {"snapshot_id": final["id"], "kind": "scenario", "format": fmt, "scenario_id": saved["id"]}
        tag = "phase6-export-" + fmt
        exported = expect(post(admin, "/reports", args, tag), 201)
        assert expect(post(admin, "/reports", args, tag), 201) == exported
        error(post(admin, "/reports", {**args, "perspective": "order"}, tag), 409, "idempotency_conflict")
        download = admin.get(BASE + f"/exports/{exported['id']}/file")
        assert download.status_code == 200 and hashlib.sha256(download.content).hexdigest() == exported["digest"]
        assert "attachment" in download.headers["content-disposition"]
        if fmt == "csv":
            assert next(csv.reader(io.StringIO(download.content.decode("utf-8-sig")))) == ["sección", "fila", "campo", "valor"]
        else:
            assert download.json()["snapshot"] == final["id"]
        error(foreign.get(BASE + f"/exports/{exported['id']}/file"), 404, "analytics_export_not_found")
    assert financial_state(owner) == before


def test_snapshot_visibility_during_concurrent_business_commit(intelligence, monkeypatch):
    new, _, _ = intelligence
    admin = new("admin")
    receiver = new("receiving")
    order = order_with(new, quantity="30", first="28")
    capture_started = Event()
    write_committed = Event()
    original = extract.bounded

    def controlled(db, sql, params, name, maximum=extract.ROW_LIMIT):
        result = original(db, sql, params, name, maximum)
        if name == "requests":
            capture_started.set()
            assert write_committed.wait(15)
        return result

    with monkeypatch.context() as fixture:
        fixture.setattr(extract, "bounded", controlled)
        with ThreadPoolExecutor(max_workers=1) as pool:
            outcome = pool.submit(captured, admin)
            try:
                assert capture_started.wait(12)
                expect(receive(receiver, order, ref="PH6-MVCC", accepted="2", delivered="2"), 201)
            finally:
                write_committed.set()
            first = outcome.result(timeout=15)
    after = captured(admin)
    assert first["counts"]["receipts"] == 1
    assert after["counts"]["receipts"] == 2
    assert result(admin, first, "/overview")["receipt_pending"] == 1
    assert result(admin, after, "/overview")["receipt_pending"] == 0


def test_exact_arithmetic_graphs_and_export_oracles():
    rows = [{"currency": "USD", "total": value} for value in ("100", "200", "300")]
    assert str(metrics.money_groups(rows, ["currency"], ["total"])[0]["total"]) == "600.00"
    assert metrics.stats([600, 1200, 1800])["median_seconds"] == 1200
    assert metrics.stats([600, 1200, 1800])["mean_seconds"] == 1200
    assert metrics.ratio(0, 0)["value"] is None
    assert decisions.safe_cell("\u200b  =1+2") == "'\u200b  =1+2"
    assert decisions.safe_cell("-350.00") == "-350.00"
    assert decisions.safe_cell("@SUM(A1)") == "'@SUM(A1)"
    test_data = {"budgets": [{"id": STAGE, "active": True, "currency": "USD", "available": "10000", "allocated": "10000"}],
                  "orders": [], "suppliers": []}
    inputs = ScenarioInput(snapshot_id=STAGE, name="Ensayo", currency="USD", hypothetical_cost="8000", price_percent="15")
    simulated = decisions.simulation(test_data, inputs)
    assert simulated["alternative_cost"] == "9200.00" and simulated["alternative_available"] == "800.00"

    moment = datetime(2026, 1, 1, tzinfo=UTC)
    cases = []
    for idx, how_long in enumerate((10, 20, 30, 21, 22)):
        action = "b" if idx < 3 else "c"
        logs = [{"activity": "a", "occurred_at": moment.isoformat()}, {"activity": action,
                    "occurred_at": (moment + timedelta(minutes=how_long)).isoformat()}]
        cases.append({"id": str(idx), "sequence": ["a", action], "events": logs, "variant": action, "complete": idx < 3,
                      "elapsed_seconds": how_long*60})
    graph = process.discover(cases)
    assert [(item["count"], item["population"]) for item in graph["variants"]] == [(3, 5), (2, 5)]
    assert graph["edges"][0]["mean_seconds"] == graph["edges"][0]["median_seconds"] == 1200
    assert graph["complete"] == 3

    raw_event = {"id": "2", "action": "requisition.submit", "resource": "requisition", "resource_id": STAGE,
                 "version": "1", "occurred_at": moment.isoformat()}
    later = {**raw_event, "id": "3", "occurred_at": (moment + timedelta(minutes=1)).isoformat()}
    tied = {**raw_event, "id": "1", "action": "requisition.created"}
    foreign = {**raw_event, "id": "4", "resource_id": "missing"}
    missing = {**raw_event, "id": "5", "occurred_at": None}
    fixture = {name: [] for name in ("rfqs", "quotes", "awards", "orders", "receipts", "invoices", "exceptions", "workflows")}
    fixture["requests"] = [{"id": STAGE, "status": "UNDER_REVIEW"}]
    trace, quality = process.canonical(fixture, [later, foreign, raw_event, missing, raw_event, tied], [])
    assert [item["source_id"] for item in trace] == ["1", "2", "3"]
    assert quality["examined"] == 6 and quality["accepted"] == quality["excluded"] == 3
    assert {item["code"] for item in quality["findings"]} == {
        "duplicate_event", "missing_event_fields", "same_timestamp", "unresolved_tenant_reference",
    }
    observed = process.discover(process.cases(fixture, trace, "request"))
    loop = next(edge for edge in observed["edges"] if edge["from"] == edge["to"])
    assert loop["occurrences"] == loop["cases"] == 1 and loop["median_seconds"] == 60
    assert observed["complete"] == 0


@pytest.mark.parametrize("elapsed, expected", [(30, "WITHIN_TARGET"), (55, "AT_RISK"), (61, "BREACHED")])
def test_sla_elapsed_natural_minutes(elapsed, expected):
    initial = datetime(2026, 1, 1, tzinfo=UTC)
    checked = initial + timedelta(minutes=elapsed)
    policy = {"target_minutes": 60, "version": 2}
    assert metrics.clock_row("approval", STAGE, initial.isoformat(), None, checked, policy)["state"] == expected
