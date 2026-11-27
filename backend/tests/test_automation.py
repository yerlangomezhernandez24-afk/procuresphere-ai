import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text
from test_enterprise import isolated as isolated
from test_enterprise import postgres as postgres
from test_payables import detail, key, order_with, payload, validated
from test_sourcing import API, PACIFIC, error, expect, parallel, receive

from app.automation.compiler import compile_graph, condition, digest
from app.automation.limits import MAX_WORKFLOW_BYTES
from app.automation.runtime import apply_node, claim, dispatch, reject_attempt
from app.automation.worker import work_once
from app.enterprise.db import Enterprise
from app.enterprise.manage import sample_id
from app.main import Settings, create_app
from app.workflows.contracts import Graph, Rule


class TestClamp:
    def test_signed_in_workflow_request_size_is_bounded(self, tmp_path):
        from app.main import Settings

        with TestClient(create_app(Settings(tmp_path / "test.sqlite3")), base_url="http://localhost") as client:
            response = client.post(API + "/workflows", headers={"Content-Type": "application/json"},
                                   content=b" " * (MAX_WORKFLOW_BYTES + 1))
            error(response, 413, "workflow_payload_too_large")

AUTO = API + "/automation"


def design(steps, connections):
    return {"nodes": [{"id": node, "name": node, "type": kind, "position": {"x": 0, "y": i * 90},
                       "config": config} for i, (node, kind, config) in enumerate(steps)],
            "edges": [{"id": f"edge{index}", "source": node, "target": target, "source_handle": branch}
                      for index, (node, branch, target) in enumerate(connections)]}


def simple(kind="delay", config=None):
    return design([("start", "start", {}), ("step", kind, config or {}), ("end", "end", {})],
                  [("start", "next", "step"), ("step", "next", "end")])


def matching_graph(timeout=120):
    return design([
        ("start", "start", {}), ("match1", "reconcile", {}),
        ("ready", "condition", {"expression": {"field": "invoice_state", "operator": "equals", "value": "REVIEW_PENDING"}}),
        ("wait", "wait_receipt", {"seconds": timeout}), ("match2", "reconcile", {}),
        ("again", "condition", {"expression": {"field": "invoice_state", "operator": "equals", "value": "REVIEW_PENDING"}}),
        ("review", "review_invoice", {"seconds": timeout, "priority": "HIGH"}), ("stop", "end", {}), ("end", "end", {}),
    ], [
        ("start", "next", "match1"), ("match1", "next", "ready"), ("ready", "yes", "review"), ("ready", "no", "wait"),
        ("wait", "next", "match2"), ("wait", "timeout", "stop"), ("match2", "next", "again"),
        ("again", "yes", "review"), ("again", "no", "stop"), ("review", "yes", "end"), ("review", "no", "stop"),
        ("review", "timeout", "stop"), ("review", "information", "stop"),
    ])


def block_dupes():
    return design([
        ("start", "start", {}), ("check", "inspect_invoice", {}),
        ("duplicate", "condition", {"expression": {"field": "duplicate", "operator": "equals", "value": True}}),
        ("hold", "notification", {"message": "Revisión de posible duplicado"}),
        ("stop", "end", {}), ("end", "end", {}),
    ], [("start", "next", "check"), ("check", "next", "duplicate"), ("duplicate", "yes", "hold"),
        ("duplicate", "no", "end"), ("hold", "next", "stop")])


def save(client, graph):
    return expect(client.post(f"{API}/workflows", json={"name": "Automatización de prueba", "graph": graph}), 201)


def compile_saved(client, workflow):
    return expect(client.post(f"{AUTO}/workflows/{workflow['id']}/compile", json={"revision": workflow["version"]}))


def publish(client, workflow, event=None):
    return client.post(f"{AUTO}/workflows/{workflow['id']}/publish", json={"revision": workflow["version"], "event": event})


def issue_run(client, workflow, invoice, token=None):
    return client.post(f"{AUTO}/executions", json={"workflow_id": workflow["id"], "revision": workflow["version"],
                      "invoice_id": invoice["id"]}, headers=key(token))


def get(client, resource, identifier):
    return expect(client.get(f"{AUTO}/{resource}/{identifier}"))


def decide(client, task, value, token=None):
    return client.post(f"{AUTO}/tasks/{task['id']}/decision", json={"revision": task["version"], "decision": value,
                       "reason": "Decisión independiente con cotejo de evidencia."}, headers=key(token))


def until(service, client, execution, state, *, limit=24):
    for _ in range(limit):
        current = get(client, "executions", execution["id"])
        if current["state"] == state:
            return current
        if current["state"] in {"FAILED", "COMPLETED", "CANCELLED"}:
            pytest.fail(str(current))
        work_once(service, "integration-worker")
    pytest.fail(str(get(client, "executions", execution["id"])))


@pytest.fixture
def automation(isolated, tmp_path):
    url, owner, accounts = isolated
    service = Enterprise(url)
    settings = Settings(tmp_path / "unused.sqlite3", postgres=url, legacy=False, automation=True)
    with ExitStack() as stack:
        app = create_app(settings)

        def new(label, organization=None):
            client = stack.enter_context(TestClient(app, base_url="http://localhost"))
            login = expect(client.post(API + "/auth/login", json=accounts[label], headers={"X-Procure-Login": "1"}))
            client.headers["X-CSRF-Token"] = login["csrf_token"]
            if organization:
                client.headers["X-Organization-ID"] = organization
            return client

        try:
            yield new, service, owner
        finally:
            service.engine.dispose()


@pytest.mark.parametrize("change,code", [
    ("cycle", "cycle"), ("disconnected", "unreachable_node"), ("reference", "missing_reference"),
    ("legacy", "design_only_node"), ("incomplete", "missing_reconciliation"),
])
def test_graph_rejects_unsafe_or_incomplete(change, code):
    graph = simple()
    if change == "cycle":
        graph["edges"][1]["target"] = "step"
    elif change == "disconnected":
        graph["nodes"].append({"id": "outside", "type": "end", "name": "Otro cierre", "position": {"x": 2, "y": 2}})
    elif change == "reference":
        graph["edges"][0]["target"] = "absent"
    elif change == "legacy":
        graph["nodes"][1]["type"] = "task"
    elif change == "incomplete":
        graph["nodes"][1]["type"] = "wait_receipt"
        graph["edges"].append({"id": "expiry", "source": "step", "target": "end", "source_handle": "timeout"})
    validation, artifact = compile_graph(Graph.model_validate(graph))
    assert not validation.valid and artifact is None and code in {item.code for item in validation.issues}


def test_rules_are_typed_and_artifacts_deterministic():
    graph = matching_graph()
    _, compiled = compile_graph(Graph.model_validate(graph))
    graph["nodes"].reverse()
    graph["edges"].reverse()
    assert digest(compiled) == digest(compile_graph(Graph.model_validate(graph))[1])
    rule = Rule(field="total", operator="greater_than", currency="CRC", value="10.0100").model_dump()
    assert condition(rule, {"total": "10.0101", "currency": "CRC"})[0] == "yes"
    assert condition(rule, {"total": "100000", "currency": "USD"})[0] == "no"
    with pytest.raises(ValidationError):
        Rule(field="total", operator="equals", value="__import__()", currency="USD")
    with pytest.raises(ValidationError):
        Graph.model_validate(simple("shell"))


def test_events_partial_approval_concurrency_and_replay(automation):
    new, service, owner = automation
    admin, ap, finance, receiving = (new(role) for role in ("admin", "payables", "finance", "receiving"))
    order = order_with(new, quantity="30", first="28")
    workflow = save(ap, matching_graph())
    compilation = compile_saved(ap, workflow)
    assert compilation["validation"]["valid"], compilation
    error(publish(ap, workflow), 403, "forbidden")
    expect(publish(admin, workflow, "InvoiceValidated"))
    with owner.connect() as db:
        assert db.execute(text("SELECT count(*) FROM automation_executions")).scalar_one() == 0
    sample = expect(ap.post(f"{AUTO}/workflows/{workflow['id']}/simulate", json={"revision": 1, "outcome": "PARTIAL_MATCH"}))
    assert "wait" in [row["node_id"] for row in sample]
    _, invoice = validated(ap, payload(order, "WF-30", qty="30"))
    for _ in range(3):
        with service.sessions.begin() as db:
            dispatch(db)
    listing = expect(ap.get(f"{AUTO}/executions"))
    assert len(listing["items"]) == 1 and listing["items"][0]["source_event"]
    execution = listing["items"][0]
    waiting = until(service, ap, execution, "WAITING_FOR_EVENT")
    assert waiting["steps"][1]["output"]["reconciliation"] == "PARTIAL_MATCH"
    expect(receive(receiving, order, ref="SYN-PHASE4-02", accepted="2", delivered="2"), 201)
    review = until(service, ap, execution, "WAITING_FOR_HUMAN")
    task = review["tasks"][0]
    error(decide(ap, task, "approve"), 403, "forbidden")
    other = new("admin", PACIFIC)
    error(other.get(f"{AUTO}/executions/{execution['id']}"), 404, "execution_not_found")
    finance_other_session = new("finance")
    first, second = parallel(lambda: decide(finance, task, "approve", "workflow-decision-one"),
                             lambda: decide(finance_other_session, task, "approve", "workflow-decision-one"))
    assert first.status_code == second.status_code == 200, (first.text, second.text)
    finished = until(service, ap, execution, "COMPLETED")
    assert {entry["action"] for entry in finished["activity"]} >= {"effect.committed", "node.waiting", "execution.completed"}
    assert detail(ap, invoice)["invoice"]["status"] == "SIMULATED_READY"
    with owner.connect() as db:
        assert db.execute(text("SELECT count(*) FROM ap_financial_decisions")).scalar_one() == 1
        assert db.execute(text("SELECT sum(quantity) FROM ap_receipt_allocations WHERE released_at IS NULL")).scalar_one() == 30
        assert db.execute(text("SELECT count(*) FROM automation_executions")).scalar_one() == 1


def test_durable_effect_fencing_version_and_cancel(automation):
    new, service, owner = automation
    admin, ap, finance = (new(role) for role in ("admin", "payables", "finance"))
    order = order_with(new, first="10")
    _, invoice = validated(ap, payload(order, "WF-CRASH"))
    version = save(ap, matching_graph())
    assert compile_saved(ap, version)["validation"]["valid"]
    responses = parallel(lambda: publish(admin, version), lambda: publish(new("admin"), version))
    assert [item.status_code for item in responses] == [200, 200]
    execution = expect(issue_run(ap, version, invoice, "recover-original"), 201)
    assert expect(issue_run(ap, version, invoice, "recover-original"), 201)["id"] == execution["id"]
    with service.sessions.begin() as db:
        start_ticket = claim(db, "first")
    with service.sessions.begin() as db:
        assert not apply_node(db, start_ticket, "first")
    def claim_in_thread(name):
        with service.sessions.begin() as db:
            return claim(db, name)

    with ThreadPoolExecutor(2) as pool:
        claims = list(pool.map(claim_in_thread, ("one", "two")))
    assert sum(ticket is not None for ticket in claims) == 1
    old = next(ticket for ticket in claims if ticket)
    with service.sessions.begin() as db:
        assert apply_node(db, old, "stopped-after-effect")
    with owner.begin() as db:
        assert db.execute(text("SELECT count(*) FROM ap_match_runs")).scalar_one() == 1
        db.execute(text("UPDATE automation_executions SET lease_until=clock_timestamp()-interval '1 second'"))
    with service.sessions.begin() as db:
        new_ticket = claim(db, "restarted")
    assert old != new_ticket
    with service.sessions.begin() as db:
        assert not apply_node(db, old, "old-fenced")
    with service.sessions.begin() as db:
        assert not apply_node(db, new_ticket, "restarted")
    newer = expect(ap.put(f"{API}/workflows/{version['id']}", json={"version": 1, "name": "Segunda edición",
                    "graph": simple()}))
    assert compile_saved(ap, newer)["validation"]["valid"]
    expect(publish(admin, newer))
    stale = publish(admin, version)
    error(stale, 409, "version_conflict")
    review = until(service, ap, execution, "WAITING_FOR_HUMAN")
    assert review["revision"] == 1 and review["attempts"][1]["state"] == "ABANDONED"
    expect(ap.post(f"{AUTO}/executions/{execution['id']}/cancel", json={}))
    error(decide(finance, review["tasks"][0], "approve"), 409, "version_conflict")
    with owner.connect() as db:
        assert db.execute(text("SELECT count(*) FROM ap_match_runs")).scalar_one() == 1
        assert db.execute(text("SELECT sum(quantity) FROM ap_receipt_allocations WHERE released_at IS NULL")).scalar_one() == 10
        assert db.execute(text("SELECT count(*) FROM ap_financial_decisions")).scalar_one() == 0


def test_timer_retry_expiry_and_revocation(automation):
    new, service, owner = automation
    admin, ap, finance = (new(role) for role in ("admin", "payables", "finance"))
    order = order_with(new, first="10")
    _, invoice = validated(ap, payload(order, "WF-TIMER"))
    workflow = save(ap, simple(config={"seconds": 1}))
    compile_saved(ap, workflow)
    expect(publish(admin, workflow))
    execution = expect(issue_run(ap, workflow, invoice), 201)
    with service.sessions.begin() as db:
        attempt = claim(db, "interrupted")
    with service.sessions.begin() as db:
        reject_attempt(db, attempt, "interrupted", "database_transient", True)
    assert get(ap, "executions", execution["id"])["state"] == "RETRY_SCHEDULED"
    with owner.begin() as db:
        db.execute(text("UPDATE automation_executions SET due_at=clock_timestamp() WHERE id=:id"), {"id": execution["id"]})
    until(service, ap, execution, "WAITING_FOR_TIMER")
    start = monotonic()
    while monotonic() - start < 1.1:
        sleep(0.1)
    until(service, ap, execution, "COMPLETED")
    review_flow = save(ap, matching_graph(timeout=2))
    compile_saved(ap, review_flow)
    expect(publish(admin, review_flow))
    execution = expect(issue_run(ap, review_flow, invoice), 201)
    waiting = until(service, ap, execution, "WAITING_FOR_HUMAN")
    with owner.begin() as db:
        db.execute(text("UPDATE memberships SET active=false WHERE user_id=:user"), {"user": sample_id("account/finance")})
    try:
        error(decide(finance, waiting["tasks"][0], "approve"), 403, "membership_required")
    finally:
        with owner.begin() as db:
            db.execute(text("UPDATE memberships SET active=true WHERE user_id=:user"), {"user": sample_id("account/finance")})
    sleep(2.1)
    finished = until(service, ap, execution, "COMPLETED")
    assert finished["tasks"][0]["state"] == "EXPIRED"
    assert detail(ap, invoice)["invoice"]["status"] == "REVIEW_PENDING"


def test_duplicate_and_rejection_follow_distinct_routes(automation):
    new, service, _ = automation
    admin, ap, finance = (new(role) for role in ("admin", "payables", "finance"))
    order = order_with(new, first="10")
    _, first = validated(ap, payload(order, "WF-ORIGINAL"))
    _, duplicate = validated(ap, payload(order, "WF-DUPLICATE"))
    workflow = save(ap, block_dupes())
    assert compile_saved(ap, workflow)["validation"]["valid"]
    expect(publish(admin, workflow))
    execution = expect(issue_run(ap, workflow, duplicate), 201)
    finished = until(service, ap, execution, "COMPLETED")
    assert any(item["node_id"] == "hold" and item["state"] == "SUCCEEDED" for item in finished["steps"])
    assert detail(ap, duplicate)["invoice"]["status"] == "VALIDATED"
    assert detail(ap, first)["invoice"]["status"] == "VALIDATED"
    other = order_with(new, first="10")
    _, invoice = validated(ap, payload(other, "WF-REJECT"))
    review = save(ap, matching_graph())
    compile_saved(ap, review)
    expect(publish(admin, review))
    execution = expect(issue_run(ap, review, invoice), 201)
    hold = until(service, ap, execution, "WAITING_FOR_HUMAN")
    expect(decide(finance, hold["tasks"][0], "reject"))
    completed = until(service, ap, execution, "COMPLETED")
    assert completed["tasks"][0]["state"] == "REJECTED"
    assert detail(ap, invoice)["invoice"]["status"] == "REJECTED"


def test_capacity_and_worker_restart_since_effect(automation):
    new, service, owner = automation
    admin, ap = new("admin"), new("payables")
    order = order_with(new, first="10")
    _, invoice = validated(ap, payload(order, "WF-WORKER"))
    workflow = save(ap, simple("reconcile"))
    compile_saved(ap, workflow)
    expect(publish(admin, workflow))
    execution = expect(issue_run(ap, workflow, invoice), 201)
    error(issue_run(ap, workflow, invoice), 409, "invoice_execution_active")
    work_once(service, "worker-a")
    with service.sessions.begin() as db:
        ticket = claim(db, "worker-a")
    with service.sessions.begin() as db:
        assert apply_node(db, ticket, "worker-a")
    with owner.begin() as db:
        db.execute(text("UPDATE automation_executions SET lease_until=clock_timestamp()-interval '1 second'"))
    if os.environ.get("PROCURE_TEST_DATABASE_URL") is not None:
        new_service = Enterprise(os.environ["PROCURE_TEST_DATABASE_URL"])
        try:
            until(new_service, ap, execution, "COMPLETED")
        finally:
            new_service.engine.dispose()
    with owner.connect() as db:
        assert db.execute(text("SELECT count(*) FROM ap_match_runs")).scalar_one() == 1


def test_early_receipt_replayed_outbox_quota_and_concurrent_cancellation(automation, monkeypatch):
    from app.automation import store

    new, service, owner = automation
    admin, ap, finance, receiver = (new(role) for role in ("admin", "payables", "finance", "receiving"))
    order = order_with(new, quantity="30", first="28")
    workflow = save(ap, matching_graph())
    compile_saved(ap, workflow)
    expect(publish(admin, workflow, "InvoiceValidated"))
    _, invoice = validated(ap, payload(order, "WF-RACE-RECEIPT", qty="30"))
    with service.sessions.begin() as db:
        assert dispatch(db)
    with service.sessions.begin() as db:
        assert dispatch(db)
    execution = expect(ap.get(f"{AUTO}/executions"))["items"][0]
    for _ in range(2):
        work_once(service, "early-receipt")
    current = get(ap, "executions", execution["id"])
    assert current["node_id"] == "ready" and current["state"] == "QUEUED"
    expect(receive(receiver, order, ref="PHASE4-EARLY-02", accepted="2", delivered="2"), 201)
    with owner.begin() as db:
        db.execute(text("UPDATE automation_outbox SET handled_at=NULL WHERE kind='InvoiceValidated'"))
    with service.sessions.begin() as db:
        dispatch(db)
    assert len(expect(ap.get(f"{AUTO}/executions"))["items"]) == 1
    other = order_with(new, first="10")
    _, alternate = validated(ap, payload(other, "WF-EXCEEDS-QUOTA"))
    monkeypatch.setattr(store, "MAX_ACTIVE", 1)
    error(issue_run(ap, workflow, alternate), 409, "runtime_capacity")
    waiting = until(service, ap, execution, "WAITING_FOR_HUMAN")
    task = waiting["tasks"][0]
    foreign = new("admin", PACIFIC)
    error(foreign.post(f"{AUTO}/executions/{execution['id']}/cancel", json={}), 404, "execution_not_found")
    cancel, decision = parallel(lambda: ap.post(f"{AUTO}/executions/{execution['id']}/cancel", json={}),
                                lambda: decide(finance, task, "approve"))
    assert cancel.status_code == 200 and decision.status_code in {200, 409}
    result = get(ap, "executions", execution["id"])
    assert result["state"] == "CANCELLED"
    assert result["tasks"][0]["state"] == ("APPROVED" if decision.status_code == 200 else "CANCELLED")
    with owner.connect() as db:
        assert db.execute(text("SELECT count(*) FROM ap_financial_decisions")).scalar_one() == (
            1 if decision.status_code == 200 else 0)
