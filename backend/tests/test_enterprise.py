import json
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from threading import Barrier
from time import monotonic, sleep
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.enterprise.db import engine_for
from app.enterprise.manage import backup_legacy, import_legacy, sample_id
from app.main import Settings, create_app
from app.workflows.contracts import WorkflowUpdate
from app.workflows.example import EXAMPLE_ID, example_workflow
from app.workflows.repository import WorkflowRepository

API = "/api/v1"
REQ = API + "/requisitions"
BUDGET = API + "/budgets"
FLOW = API + "/workflows"
NORTH = str(sample_id("northstar"))
PACIFIC = str(sample_id("pacific"))
DEPT = str(sample_id("northstar/dept"))
CENTER = str(sample_id("northstar/center"))
BUDGET_ID = str(sample_id("northstar/budget"))
LOGIN = {"X-Procure-Login": "1"}


@pytest.fixture(scope="module")
def postgres():
    app = os.getenv("PROCURE_TEST_DATABASE_URL")
    owner = os.getenv("PROCURE_TEST_OWNER_URL")
    demo = os.getenv("PROCURE_TEST_DEMO")
    if not (app and owner and demo):
        pytest.skip("Se requiere la base aislada preparada por Test-Local.ps1.")
    if not make_url(app).database.startswith("procuresphere_test_") or make_url(app).database != make_url(owner).database:
        pytest.fail("Las pruebas requieren su propia base PostgreSQL.")
    engine = engine_for(owner)
    try:
        with engine.connect() as connection:
            assert connection.execute(text("SELECT current_database()")).scalar_one() == make_url(app).database
            assert "PostgreSQL" in connection.execute(text("SELECT version()")).scalar_one()
        yield app, engine, json.loads(Path(demo).read_text(encoding="utf-8"))
    finally:
        engine.dispose()


@pytest.fixture
def isolated(postgres):
    _, engine, _ = postgres
    with engine.begin() as conn:
        conn.execute(text("""
          TRUNCATE integration_corrections,integration_attempts,integration_outbox,integration_inbox,integration_mappings,integration_connectors,
                   integration_events,ai_document_reviews,ai_run_events,ai_proposals,ai_runs,ai_passages,ai_knowledge,
                   ai_mcp_grants,ai_evaluations,ai_runtime_probes,automation_activity,automation_incidents,automation_tasks,automation_attempts,automation_steps,
                   automation_executions,automation_outbox,automation_versions,automation_workers,
                   ap_financial_decisions,ap_exceptions,ap_receipt_allocations,ap_match_runs,
                   ap_invoice_lines,ap_invoice_revisions,ap_invoices,ap_policies,ap_extractions,ap_documents,
                   procurement_idempotency,budget_movements,budget_commitments,goods_receipt_lines,goods_receipts,
                   purchase_order_lines,purchase_orders,sourcing_awards,quote_revisions,rfq_invitations,rfqs,
                   idempotency_records,budget_reservations,approval_decisions,requisition_lines,requisitions,
                   audit_events,login_attempts,auth_sessions
        """))
        conn.execute(text("DELETE FROM budgets WHERE id NOT IN (:north,:pacific)"),
                     {"north": sample_id("northstar/budget"), "pacific": sample_id("pacific/budget")})
        conn.execute(text("UPDATE budgets SET reserved=0,committed=0,active=true,version=1,allocated=CASE WHEN org_id=:north THEN 10000 ELSE 3500 END"),
                     {"north": NORTH})
    return postgres


@pytest.fixture
def web(isolated, tmp_path):
    url, _, accounts = isolated
    settings = Settings(tmp_path / "unused.sqlite3", postgres=url, legacy=False)
    with ExitStack() as stack:
        def client(label=None, org=None):
            api = stack.enter_context(TestClient(create_app(settings), base_url="http://localhost"))
            if label:
                reply = api.post(API + "/auth/login", json=accounts[label], headers=LOGIN)
                assert reply.status_code == 200
                identity = reply.json()
                api.headers.update({"X-CSRF-Token": identity["csrf_token"]})
                if org:
                    api.headers["X-Organization-ID"] = org
            return api
        yield client, accounts


def purchase(amount="900.00", qty="1", dept=DEPT, center=CENTER):
    return {"department_id": dept, "cost_center_id": center,
            "justification": "Equipos de pruebas", "needed_on": datetime.now(UTC).date().isoformat(),
            "currency": "USD", "priority": "NORMAL",
            "lines": [{"description": "Computadora", "quantity": qty, "unit_cost": amount}]}


def created(api, payload=None):
    result = api.post(REQ, json=payload or purchase())
    assert result.status_code == 201, result.text
    return result.json()


def move(api, record, operation, key=None, **fields):
    return api.post(f"{REQ}/{record['id']}/{operation}", json={"version": record["version"], **fields},
                    headers={"Idempotency-Key": key} if key else {})


def reviewed(requester, approver, amount="900.00"):
    item = created(requester, purchase(amount))
    sent = move(requester, item, "submit")
    assert sent.status_code == 200, sent.text
    review = move(approver, sent.json(), "review")
    assert review.status_code == 200, review.text
    return review.json()


def test_login_session_csrf_and_logout(web):
    new, accounts = web
    api = new()
    assert api.get(FLOW).status_code == 401
    schema = api.get(API + "/openapi.json").json()
    assert schema["components"]["securitySchemes"]["APIKeyCookie"]["name"] == "procure_session"
    assert schema["paths"][FLOW]["get"]["security"] == [{"APIKeyCookie": []}]
    approval = schema["paths"][REQ + "/{req_id}/approve"]["post"]
    assert {"idempotency-key", "x-csrf-token", "x-organization-id"}.issubset(
        {param["name"].lower() for param in approval["parameters"]}
    )
    assert api.post(API + "/auth/login", json=accounts["requester"]).status_code == 403
    response = api.post(API + "/auth/login", json=accounts["requester"], headers=LOGIN)
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api/v1" in cookie
    assert api.get(API + "/auth/me").json()["active_organization"] == NORTH
    assert api.post(REQ, json=purchase()).json()["detail"]["code"] == "csrf_invalid"
    token = response.json()["csrf_token"]
    assert api.post(REQ, json=purchase(), headers={"X-CSRF-Token": token, "Origin": "http://other.test"}).status_code == 403
    assert api.post(API + "/auth/logout", json={}, headers={"X-CSRF-Token": token}).status_code == 204
    assert api.get(API + "/auth/me").status_code == 401


def test_password_failure_disabled_and_rate_limit(web):
    new, accounts = web
    api = new()
    def login(data):
        return api.post(API + "/auth/login", json=data, headers=LOGIN)
    wrong = {**accounts["requester"], "password": "synthetic mismatch"}
    failed = login(wrong)
    assert failed.status_code == 401
    assert login(accounts["disabled"]).json() == failed.json()
    assert login({**wrong, "email": "unknown@procuresphere.test"}).json() == failed.json()
    assert all(login(wrong).status_code == 401 for _ in range(7))
    assert login(wrong).status_code == 429


def test_expiration_and_disabled_membership(web, isolated):
    new, _ = web
    _, engine, _ = isolated
    api = new("requester")
    with engine.begin() as conn:
        conn.execute(text("UPDATE auth_sessions SET expires_at = now() - interval '1 second'"))
    assert api.get(REQ).status_code == 401
    api = new("requester")
    admin = new("admin", NORTH)
    usr = api.get(API + "/auth/me").json()["id"]
    change = {"roles": ["requester"], "department_id": DEPT, "active": False}
    try:
        assert admin.put(API + "/memberships/" + usr, json=change).status_code == 200
        assert api.get(REQ).status_code == 403
    finally:
        assert admin.put(API + "/memberships/" + usr, json={**change, "active": True}).status_code == 200


def test_tenant_scoping_reads_writes_and_roles(web):
    new, _ = web
    a, b, admin = new("requester"), new("pacific"), new("admin", NORTH)
    item = created(a)
    graph = example_workflow().model_dump(mode="json")
    workflow = a.post(FLOW, json=graph).json()
    assert a.get(REQ, headers={"X-Organization-ID": PACIFIC}).status_code == 403
    assert a.get(REQ, headers={"X-Role": "org_admin"}).status_code == 200
    assert a.get(API + "/memberships", headers={"X-Role": "org_admin"}).status_code == 403
    assert a.post(REQ, json={**purchase(), "roles": ["org_admin"]}).status_code == 422
    assert b.get(REQ + "/" + item["id"]).status_code == 404
    assert b.put(REQ + "/" + item["id"], json={**purchase(), "version": 1}).status_code == 404
    assert b.get(FLOW + "/" + workflow["id"]).status_code == 404
    assert b.put(FLOW + "/" + workflow["id"], json={**graph, "version": 1}).status_code == 404
    assert b.get(BUDGET + "/" + BUDGET_ID).status_code == 404
    assert b.put(BUDGET + "/" + BUDGET_ID, json={"version": 1, "allocated": "1.00", "active": True}).status_code == 404
    assert move(new("pacific_approver"), item, "approve", "cross-tenant").status_code == 404
    assert b.post(REQ, json=purchase()).status_code in (403, 422)
    b_admin = admin.get(API + "/auth/me", headers={"X-Organization-ID": PACIFIC})
    assert b_admin.json()["active_organization"] == PACIFIC
    assert admin.get(REQ + "/" + item["id"], headers={"X-Organization-ID": PACIFIC}).status_code == 404
    audit = admin.get(API + "/audit-events", headers={"X-Organization-ID": PACIFIC}).json()
    assert audit["items"] == []


def test_role_and_self_approval_guards(web):
    new, _ = web
    applicant, admin, auditor, other = new("requester"), new("admin", NORTH), new("auditor"), new("approver")
    item = created(applicant)
    submitted = move(applicant, item, "submit").json()
    change = {"roles": ["requester", "approver"], "department_id": DEPT, "active": True}
    url = API + "/memberships/" + item["requester_id"]
    try:
        assert admin.put(url, json=change).status_code == 200
        attempted = move(applicant, submitted, "review")
        assert attempted.status_code == 403 and attempted.json()["detail"]["code"] == "self_approval_forbidden"
        underway = move(other, submitted, "review").json()
        assert move(applicant, underway, "approve", "self-approval").status_code == 403
        assert move(auditor, underway, "approve", "audit-denied").status_code == 403
        assert auditor.get(REQ + "/" + item["id"]).status_code == 200
        assert auditor.put(BUDGET + "/" + BUDGET_ID, json={"version": 1, "allocated": "1.00", "active": True}).status_code == 403
        assert auditor.get(API + "/audit-events").status_code == 200
    finally:
        assert admin.put(url, json={**change, "roles": ["requester"]}).status_code == 200


def test_exact_totals_edit_stale_and_state_guards(web):
    new, _ = web
    req, approver = new("requester"), new("approver")
    item = created(req, purchase("3.35", "1.235"))
    assert item["status"] == "DRAFT" and item["total"] == "4.14"
    assert item["lines"][0]["total"] == "4.14"
    assert move(approver, item, "review").status_code == 409
    url = REQ + "/" + item["id"]
    body = {**purchase("2.10", "3"), "version": 1}
    changed = req.put(url, json=body)
    assert changed.status_code == 200 and changed.json()["total"] == "6.30"
    assert req.put(url, json=body).json()["detail"]["code"] == "version_conflict"
    submitted = move(req, changed.json(), "submit").json()
    assert req.put(url, json={**body, "version": submitted["version"]}).status_code == 409
    assert req.put(url, json={**body, "status": "APPROVED"}).status_code == 422


@pytest.mark.parametrize("amount,quantity", [("0", "1"), ("1.001", "1"), ("-1", "1"), ("5", "0.0001"), ("1", "-2")])
def test_reject_invalid_monetary_scale(web, amount, quantity):
    new, _ = web
    assert new("requester").post(REQ, json=purchase(amount, quantity)).status_code == 422


def test_rejection_and_preapproval_cancellation(web):
    new, _ = web
    requester, approver = new("requester"), new("approver")
    underway = reviewed(requester, approver)
    assert move(approver, underway, "reject").status_code == 422
    rejected = move(approver, underway, "reject", reason="Requiere especificación técnica.")
    assert rejected.status_code == 200 and rejected.json()["status"] == "REJECTED"
    assert move(approver, rejected.json(), "approve", "reject-approval").status_code == 409
    detail = requester.get(REQ + "/" + underway["id"]).json()
    assert detail["decisions"][0]["reason"] == "Requiere especificación técnica."
    next_item = created(requester)
    cancelled = move(requester, next_item, "cancel").json()
    assert cancelled["status"] == "CANCELLED"
    assert move(requester, cancelled, "submit").status_code == 409


def test_approval_reserve_idempotency_and_audit(web):
    new, accounts = web
    requester, approver, auditor = new("requester"), new("approver"), new("auditor")
    detail = purchase("900.00", "5")
    detail["lines"].append({"description": "Monitores", "quantity": "5", "unit_cost": "180.00"})
    req = created(requester, detail)
    assert req["total"] == "5400.00"
    reviewed_item = move(approver, move(requester, req, "submit").json(), "review").json()
    approved = move(approver, reviewed_item, "approve", "northstar-demo")
    assert approved.status_code == 200, approved.text
    result = approved.json()
    assert result["status"] == "APPROVED" and result["reservation_id"]
    assert move(approver, reviewed_item, "approve", "northstar-demo").json() == result
    mismatch = move(approver, reviewed_item, "approve", "northstar-demo", reason="Intento distinto.")
    assert mismatch.status_code == 409 and mismatch.json()["detail"]["code"] == "idempotency_conflict"
    assert move(requester, result, "cancel").status_code == 409
    assert move(approver, result, "approve", "new-key-same-request").status_code == 409
    budget = auditor.get(BUDGET + "/" + BUDGET_ID).json()
    assert budget["available"] == "4600.00" and budget["reserved"] == "5400.00"
    holds = auditor.get(API + "/budget-reservations", params={"budget_id": BUDGET_ID}).json()
    assert len(holds) == 1 and holds[0]["amount"] == "5400.00"
    events = auditor.get(API + "/audit-events").json()["items"]
    approval = next(event for event in events if event["action"] == "requisition.approve")
    assert approval["actor"] == "Jordan Vega" and approval["new_state"] == "APPROVED"
    assert approval["previous_state"] == "UNDER_REVIEW" and approval["correlation_id"] == approved.headers["X-Request-Id"]
    assert accounts["approver"]["password"] not in json.dumps(events)
    assert approver.headers["X-CSRF-Token"] not in json.dumps(events)
    assert auditor.put(API + "/audit-events/" + approval["id"], json={}).status_code in (404, 405)
    totals = auditor.get(API + "/dashboard").json()
    assert totals["approved"] == 1 and totals["budget"][0]["reserved"] == "5400.00"


def test_concurrent_approvals_compete_for_one_budget(web, isolated):
    new, _ = web
    requester, a, b, manager = [new(label) for label in ("requester", "approver", "reviewer", "budget")]
    smaller = manager.put(BUDGET + "/" + BUDGET_ID, json={"version": 1, "allocated": "1000.00", "active": True})
    assert smaller.status_code == 200, smaller.text
    items = (reviewed(requester, a, "700.00"), reviewed(requester, b, "600.00"))
    start = Barrier(2)
    def attempt(args):
        api, item, key = args
        start.wait(timeout=5)
        return move(api, item, "approve", key)
    _, engine, _ = isolated
    with ThreadPoolExecutor(max_workers=2) as pool:
        with engine.begin() as guard:
            guard.execute(text("SELECT id FROM budgets WHERE org_id=:org AND id=:id FOR UPDATE"),
                          {"org": NORTH, "id": BUDGET_ID})
            futures = [pool.submit(attempt, args) for args in [(a, items[0], "compete-one"), (b, items[1], "compete-two")]]
            with engine.connect() as observer:
                deadline = monotonic() + 5
                waiting = 0
                while waiting != 2 and monotonic() < deadline:
                    observer.execute(text("SELECT pg_stat_clear_snapshot()"))
                    waiting = observer.execute(text("""
                        SELECT count(*) FROM pg_stat_activity WHERE datname=current_database()
                        AND usename='procure_app' AND wait_event_type='Lock'
                        AND query LIKE '%SELECT id,allocated,reserved FROM budgets%'
                    """)).scalar_one()
                    if waiting != 2:
                        sleep(0.05)
                assert waiting == 2
        replies = [job.result(timeout=10) for job in futures]
    assert sorted(response.status_code for response in replies) == [200, 409]
    assert next(res for res in replies if res.status_code == 409).json()["detail"]["code"] == "insufficient_budget"
    with engine.connect() as connection:
        entries = connection.execute(text("SELECT status FROM requisitions ORDER BY status")).scalars().all()
        assert entries == ["APPROVED", "UNDER_REVIEW"]
        rows = connection.execute(text("SELECT amount FROM budget_reservations")).scalars().all()
        assert len(rows) == 1 and rows[0] in (600, 700)
        assert connection.execute(text("SELECT count(*) FROM approval_decisions")).scalar_one() == 1
        assert connection.execute(text("SELECT count(*) FROM idempotency_records")).scalar_one() == 1
        assert connection.execute(text("SELECT count(*) FROM audit_events WHERE action='budget.reserved'")).scalar_one() == 1
    balance = manager.get(BUDGET + "/" + BUDGET_ID).json()
    assert balance["available"] in ("300.00", "400.00")


def test_actual_postgres_rollback_on_audit_insert_failure(web, isolated):
    new, _ = web
    requester, approver, budget_manager = [new(label) for label in ("requester", "approver", "budget")]
    pending = reviewed(requester, approver)
    _, engine, _ = isolated
    with engine.begin() as conn:
        conn.execute(text("""
            CREATE FUNCTION phase1_test_reject_audit() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN IF NEW.action='requisition.approve' THEN RAISE EXCEPTION 'test audit rejection'; END IF;
            RETURN NEW; END;
            $$
        """))
        conn.execute(text("""
            CREATE TRIGGER phase1_test_audit BEFORE INSERT ON audit_events
            FOR EACH ROW EXECUTE FUNCTION phase1_test_reject_audit()
        """))
    try:
        assert move(approver, pending, "approve", "rollback-real").status_code == 503
        assert requester.get(REQ + "/" + pending["id"]).json()["status"] == "UNDER_REVIEW"
        assert budget_manager.get(BUDGET + "/" + BUDGET_ID).json()["reserved"] == "0.00"
        with engine.connect() as connection:
            for table in ("budget_reservations", "approval_decisions", "idempotency_records"):
                assert connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0
    finally:
        with engine.begin() as conn:
            conn.execute(text("DROP TRIGGER phase1_test_audit ON audit_events"))
            conn.execute(text("DROP FUNCTION phase1_test_reject_audit()"))
    assert move(approver, pending, "approve", "rollback-real").status_code == 200


def test_budget_management_and_membership_admin(web):
    new, _ = web
    manager, admin = new("budget"), new("admin", NORTH)
    year = datetime.now(UTC).year
    body = {"cost_center_id": CENTER, "currency": "USD",
            "starts_on": f"{year}-01-01", "ends_on": f"{year}-12-31", "allocated": "1200.00"}
    assert manager.post(BUDGET, json=body).json()["detail"]["code"] == "budget_period_overlap"
    assert manager.post(BUDGET, json={**body, "currency": "CRC"}).status_code == 201
    assert manager.post(BUDGET, json={**body, "cost_center_id": str(sample_id("pacific/center"))}).status_code == 404
    assert admin.post(BUDGET, json=body).status_code == 403
    account = {"name": "Tester de membresía", "email": f"qa-{uuid4().hex[:10]}@procuresphere.test",
               "password": uuid4().hex, "roles": ["auditor"], "department_id": DEPT}
    member = admin.post(API + "/memberships", json=account)
    assert member.status_code == 201, member.text
    assert "password" not in member.json()
    viewer = new()
    assert viewer.post(API + "/auth/login", json={k: account[k] for k in ("email", "password")}, headers=LOGIN).status_code == 200
    assert viewer.get(API + "/audit-events").status_code == 200
    assert admin.put(API + "/memberships/" + admin.get(API + "/auth/me").json()["id"],
                     json={"roles": ["auditor"], "active": True}).json()["detail"]["code"] == "last_admin"


def test_database_rejects_cross_tenant_foreign_keys_and_audit_mutation(web, isolated):
    new, _ = web
    item = created(new("requester"))
    app_url, owner, _ = isolated
    with pytest.raises(IntegrityError) as exc, owner.begin() as connection:
        connection.execute(text("""
            INSERT INTO budget_reservations(org_id,id,requisition_id,budget_id,cost_center_id,currency,amount)
            VALUES (:org,:id,:req,:budget,:center,'USD',1)
        """), {"org": NORTH, "id": uuid4(), "req": item["id"], "budget": sample_id("pacific/budget"), "center": CENTER})
    assert exc.value.orig.sqlstate == "23503"
    client_role = engine_for(app_url)
    try:
        with pytest.raises(DBAPIError) as exc, client_role.begin() as connection:
            connection.execute(text("UPDATE audit_events SET action='forbidden'"))
        assert exc.value.orig.sqlstate == "42501"
    finally:
        client_role.dispose()


def test_workflow_revision_conflict_and_app_restart(web):
    new, _ = web
    api, second = new("requester"), new("requester")
    example = api.get(FLOW + "/" + str(EXAMPLE_ID)).json()
    assert example["validation"]["valid"]
    sample = example_workflow().model_dump(mode="json")
    saved = api.post(FLOW, json=sample)
    uri = FLOW + "/" + saved.json()["id"]
    version = {**sample, "description": "PostgreSQL", "version": 1}
    assert api.put(uri, json=version).json()["version"] == 2
    assert second.put(uri, json=version).status_code == 409
    assert second.get(uri).json()["description"] == "PostgreSQL"
    assert second.get(API + "/status").json()["execution_enabled"] is False


def test_legacy_backup_preserves_all_revisions_and_graphs(isolated, tmp_path):
    _, engine, _ = isolated
    source = tmp_path / "legacy.sqlite3"
    legacy = WorkflowRepository(source)
    legacy.initialize()
    sample = example_workflow()
    first = legacy.create(sample)
    second = legacy.update(first.id, WorkflowUpdate(**sample.model_dump(), version=1))
    assert second.version == 2
    snapshot, digest = backup_legacy(source, tmp_path / "backups")
    assert snapshot.is_file() and snapshot.with_suffix(".sha256").exists() and source.exists()
    tenant = uuid4()
    with Session(engine) as db, db.begin():
        db.execute(text("INSERT INTO organizations VALUES (:id,:slug,'Import fixture')"), {"id": tenant, "slug": tenant.hex})
        assert import_legacy(db, tenant, snapshot, digest) == (2, 3)
        assert import_legacy(db, tenant, snapshot, digest) is None
        saved = db.execute(text("SELECT version,graph_json FROM workflow_revisions WHERE org_id=:org AND workflow_id=:flow ORDER BY version"),
                           {"org": tenant, "flow": first.id}).all()
        assert [row.version for row in saved] == [1, 2]
        assert all(row.graph_json == sample.graph.model_dump(mode="json") for row in saved)

