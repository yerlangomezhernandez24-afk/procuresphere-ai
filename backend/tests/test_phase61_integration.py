"""Run the critical cases against local API, worker, ERP processes and PostgreSQL."""
import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import httpx2
import pytest
from sqlalchemy import text
from test_automation import compile_saved, issue_run, matching_graph, publish, save
from test_automation import get as get_execution
from test_enterprise import isolated as isolated
from test_enterprise import postgres as postgres
from test_payables import order_with, payload, validated
from test_sourcing import API, NORTH, PACIFIC, awarded, error, expect, issue, order_for

from app.integration.contracts import ExternalOrder, Mapping
from app.integration.mapping import DEFAULT, EXAMPLE, transform
from app.integration.security import (
    Identity,
    InvalidSignature,
    create_vault,
    local_port,
    signed,
    validate_shape,
    vault,
    verify,
)

BASE = API + "/integration"
STARTUP = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def test_contracts_signature_and_destination(monkeypatch):
    identity = Identity(uuid4(), uuid4(), 2, uuid4())
    secret, raw = b"example-for-cryptographic-unit-test", b'{"synthetic":true}'
    headers = signed(secret, identity, "receipt", raw)
    assert verify(secret, headers, "receipt", raw) == identity
    for changed, context in ((raw+b" ", "receipt"), (raw, "event")):
        with pytest.raises(InvalidSignature):
            verify(secret, headers, context, changed)
    with pytest.raises(InvalidSignature):
        verify(secret, signed(secret, identity, "receipt", raw, 1), "receipt", raw)
    with pytest.raises(ValueError):
        validate_shape(b"["*13+b"]"*13)
    assert transform(EXAMPLE, DEFAULT).value == "3000.00"
    with pytest.raises(ValueError):
        ExternalOrder.model_validate({**transform(EXAMPLE, DEFAULT).model_dump(), "value": "2999.99"})
    with pytest.raises(ValueError):
        Mapping.model_validate({"fields": {}})
    for destination in ("8107", "0", "localhost", "65536"):
        monkeypatch.setenv("PROCURE_ERP_PORT", destination)
        with pytest.raises(ValueError):
            local_port("PROCURE_ERP_PORT")


def free_ports():
    with ExitStack() as stack:
        ports = []
        for number in range(18300, 18800):
            item = stack.enter_context(socket.socket())
            try:
                item.bind(("127.0.0.1", number))
            except OSError:
                continue
            ports.append(number)
            if len(ports) == 2:
                return ports
    raise RuntimeError("No hay puertos de ensayo disponibles.")


def eventually(check, seconds=23):
    end = time.monotonic()+seconds
    while time.monotonic() < end:
        try:
            value = check()
            if value:
                return value
        except (OSError, httpx2.TransportError):
            pass
        time.sleep(.12)
    raise AssertionError("El estado esperado no se observó en el tiempo del ensayo.")


class Process:
    def __init__(self, folder, name, args, env):
        self.log = folder / (name + ".log")
        with self.log.open("wb") as output:
            self.process = subprocess.Popen([sys.executable, "-m", *args], cwd=Path(__file__).parents[1], env=env,
                                            stdout=output, stderr=subprocess.STDOUT, creationflags=STARTUP)

    def stop(self):
        if self.process.poll() is None:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/PID", str(self.process.pid), "/T", "/F"],
                               capture_output=True, check=False, creationflags=STARTUP)
            else:
                self.process.terminate()
            self.process.wait(timeout=10)

    def exit(self, code):
        deadline = time.monotonic()+25
        while self.process.poll() is None and time.monotonic()<deadline:
            time.sleep(.1)
        assert self.process.poll() == code, self.log.read_text(errors="replace")[-2500:]


def health(port):
    try:
        return httpx2.get(f"http://127.0.0.1:{port}/health", timeout=.8).status_code == 200
    except httpx2.TransportError:
        return False


def mutation(client, path, data, status=200):
    return expect(client.post(BASE + path, json=data), status)


def order_rows(client, order):
    return expect(client.get(BASE + "/outbox", params={"resource": order["id"]}))["items"]


def sync_row(client, order, state):
    matches = order_rows(client, order)
    return matches[0] if matches and matches[0]["state"] == state else None


@pytest.mark.skipif(os.getenv("PROCURE_INTEGRATION_REAL") != "1", reason="Usar Test-IntegrationE2E.ps1 para la prueba de procesos.")
def test_real_roundtrip_crashes_and_isolation(isolated, tmp_path, monkeypatch):
    url, owner, accounts = isolated
    app_port, erp_port = free_ports()
    vault_path, erp_db = tmp_path/"proof.dpapi", tmp_path/"erp.sqlite3"
    create_vault(vault_path)
    monkeypatch.setenv("PROCURE_INTEGRATION_VAULT", str(vault_path))
    root = vault()
    environment = {**os.environ, "PROCURE_DATABASE_URL": url, "PROCURE_INTEGRATION_VAULT": str(vault_path),
                   "PROCURE_ERP_DB": str(erp_db), "PROCURE_ERP_PORT": str(erp_port), "PROCURE_HUB_PORT": str(app_port),
                   "PROCURE_AI": "", "PROCURE_AUTOMATION": "1", "PYTHONUTF8": "1"}
    with ExitStack() as stack:
        def spawn(name, args, **extra):
            proc = Process(tmp_path, name, args, {**environment, **extra})
            stack.callback(proc.stop)
            return proc

        def erp(name, fault=""):
            child = spawn(name, ["uvicorn", "app.integration.sandbox:app", "--host", "127.0.0.1", "--port", str(erp_port),
                                 "--no-access-log"], PROCURE_ERP_FAULT=fault)
            eventually(lambda: health(erp_port) or (fault and child.process.poll() in (73,74)))
            return child

        app_args = ["uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(app_port), "--no-access-log"]
        app = spawn("api", app_args)
        base = f"http://127.0.0.1:{app_port}"
        eventually(lambda: httpx2.get(base + API + "/health").status_code == 200)
        clients = {}

        def new(label, org=None):
            if (label, org) not in clients:
                client = stack.enter_context(httpx2.Client(base_url=base, timeout=10, trust_env=False))
                if label:
                    result = expect(client.post(API+"/auth/login", json=accounts[label], headers={"X-Procure-Login": "1"}))
                    client.headers["X-CSRF-Token"] = result["csrf_token"]
                    if org:
                        client.headers["X-Organization-ID"] = org
                clients[(label,org)] = client
            return clients[(label,org)]

        admin, auditor, receiver, vendor = (new(role) for role in ("admin","auditor","receiving","vendor_atlas"))
        foreign, anon = new("admin", PACIFIC), new(None)
        service = erp("erp-ready")
        connector = mutation(admin,"/connectors",{"name":"ERP de ensayo","max_attempts":8},201)
        connector_path = "/connectors/" + connector["id"]
        probe = mutation(admin,connector_path+"/command",{"revision":connector["revision"],"action":"test"})
        assert probe["last_test_result"] == "OK" and probe["sandbox"]["orders"] == 0
        connector = mutation(admin,connector_path+"/command",{"revision":probe["revision"],"action":"activate"})
        assert connector["state"] == "ACTIVE"
        for denied in (auditor,receiver,vendor):
            error(denied.post(BASE+"/connectors",json={"name": "denied"}),403,"forbidden")
        error(foreign.get(BASE+connector_path),404,"connector_not_found")
        assert expect(foreign.get(BASE+"/outbox"))["items"] == []
        schema = expect(admin.get(BASE+"/schemas"))
        assert len(schema["contracts"]) == 3
        assert mutation(admin, "/mappings/preview", {"fields": schema["default_mapping"]["fields"]})["valid"]
        assert expect(admin.get(BASE+"/retention"))["dry_run"]
        service.stop()

        # The official issue rolls back if its event cannot be created.
        award, _ = awarded(new,budget="120.00",price="100.00",qty="30")
        ready = order_for(new,award)
        with owner.begin() as db:
            db.execute(text("""CREATE FUNCTION phase61_reject_event() RETURNS trigger LANGUAGE plpgsql AS $$
                 BEGIN IF NEW.event_type='purchase.order.issued' THEN RAISE EXCEPTION 'controlled fixture'; END IF;
                       RETURN NEW; END $$"""))
            db.execute(text("CREATE TRIGGER phase61_test BEFORE INSERT ON integration_events FOR EACH ROW EXECUTE FUNCTION phase61_reject_event()"))
        try:
            assert issue(new("procurement"),ready).status_code == 503
            assert order_rows(admin,ready) == []
            with owner.connect() as db:
                assert db.execute(text("SELECT state FROM purchase_orders WHERE id=:id"), {"id":ready["id"]}).scalar_one() == "APPROVED"
                assert db.execute(text("SELECT count(*) FROM budget_commitments WHERE order_id=:id"), {"id":ready["id"]}).scalar_one() == 0
        finally:
            with owner.begin() as db:
                db.execute(text("DROP TRIGGER phase61_test ON integration_events"))
                db.execute(text("DROP FUNCTION phase61_reject_event()"))
        order = expect(issue(new("procurement"),ready))
        pending = sync_row(admin,order,"PENDING")
        assert pending is not None
        worker = spawn("worker-offline", ["app.integration.worker"])
        eventually(lambda: sync_row(admin,order,"RETRY"))
        before = erp("erp-before-commit","before_commit")
        before.exit(73)
        with sqlite3.connect(erp_db) as db:
            assert db.execute("SELECT count(*) FROM orders").fetchone()[0] == 0
        after = erp("erp-after-commit","after_commit")
        after.exit(74)
        with sqlite3.connect(erp_db) as db:
            assert db.execute("SELECT count(*) FROM orders").fetchone()[0] == 1
        worker.stop()

        normal = erp("erp-recovered")
        claimed = spawn("worker-crash-before-http", ["app.integration.worker"], PROCURE_INTEGRATION_WORKER_FAULT="after_claim")
        claimed.exit(75)
        still = sync_row(admin,order,"LEASED")
        assert still
        early = spawn("worker-crash-after-ack", ["app.integration.worker"], PROCURE_INTEGRATION_WORKER_FAULT="after_ack")
        early.exit(76)
        first = spawn("worker-a", ["app.integration.worker"])
        second = spawn("worker-b", ["app.integration.worker"])
        delivered = eventually(lambda: sync_row(admin,order,"DELIVERED"))
        details = expect(admin.get(BASE+"/outbox/"+delivered["id"]))
        assert {"LEASE_EXPIRED","TRANSPORT_UNAVAILABLE","DELIVERED"} <= {attempt["outcome"] for attempt in details["attempts"]}
        with sqlite3.connect(erp_db) as db:
            assert db.execute("SELECT count(*) FROM orders").fetchone()[0] == 1
            assert db.execute("SELECT count(*) FROM deliveries").fetchone()[0] == 1
        for viewer,status in ((foreign,404),(vendor,403)):
            assert viewer.get(BASE+"/outbox/"+delivered["id"]).status_code == status
            assert viewer.get(BASE+"/outbox/"+delivered["id"]+"/file").status_code == status
        file = admin.get(BASE+"/outbox/"+delivered["id"]+"/file")
        assert file.status_code == 200 and file.headers["x-content-sha256"]

        def receipt(quantity, ref):
            return {"id":str(uuid4()),"order_id":order["id"],"correlation_id":delivered["correlation_id"],
                    "contract_version":1,"occurred_at":datetime.now(UTC).isoformat(),"reference":ref,
                    "lines":[{"position":1,"delivered":quantity,"accepted":quantity,"rejected":"0"}]}

        def signed_callback(body, *, raw=None, epoch=None, version=1):
            payload = json.dumps(body,separators=(",",":")).encode()
            identity = Identity(UUID(NORTH),UUID(connector["id"]),version,UUID(body["id"]))
            return anon.post(BASE+"/webhooks/receipts",content=payload if raw is None else raw,
                             headers=signed(root,identity,"receipt",payload,epoch))

        ap = new('payables')
        _, invoice = validated(ap,payload(order,'HUB-WORKFLOW-30',qty='30'))
        workflow = save(admin,matching_graph())
        assert compile_saved(admin,workflow)['validation']['valid']
        expect(publish(admin,workflow))
        execution = expect(issue_run(ap,workflow,invoice),201)
        spawn('workflow-worker',['app.automation.worker'])
        eventually(lambda: get_execution(admin,'executions',execution['id'])['state']=='WAITING_FOR_EVENT')
        partial, final = receipt("28","ERP-28"), receipt("2","ERP-02")
        error(signed_callback(partial,raw=b"{}"),401,"invalid_webhook_signature")
        error(signed_callback(partial,epoch=1),401,"invalid_webhook_signature")
        unsupported = {**partial,"operation":"approve_payment"}
        error(signed_callback(unsupported),422,"unsupported_inbound_contract")
        assert expect(admin.get(BASE+"/inbox"))["items"] == []
        proposal = mutation(admin,connector_path+"/sandbox/receipts",partial,202)
        repeated = mutation(admin,connector_path+"/sandbox/receipts",partial,202)
        assert proposal["id"] == repeated["id"] and proposal["state"] == "IN_REVIEW"
        receipt_route = "/inbox/" + proposal["id"]
        assert admin.post(BASE+receipt_route+"/review",json={"action":"apply","reason":"Caso sintético."}).status_code == 403
        assert foreign.get(BASE+receipt_route).status_code == 404
        result = mutation(receiver,receipt_route+"/review",{"action":"apply","reason":"Verificación de entrega."})
        assert result["result"]["order_state"] == "PARTIALLY_RECEIVED"
        eventually(lambda: get_execution(admin,'executions',execution['id'])['state']=='COMPLETED')
        with owner.connect() as db:
            assert str(db.execute(text("SELECT accepted FROM purchase_order_lines WHERE order_id=:id"),{"id":order["id"]}).scalar_one()) == "28.000"
        file_preview = mutation(receiver,'/files/receipts?mode=preview',{'connector_id':connector['id'],'rows':[final]},202)
        assert file_preview['rows']==[{'row':1,'status':'VALID'}]
        assert len(expect(receiver.get(BASE+'/inbox'))['items'])==1
        generated = mutation(admin,connector_path+"/sandbox/receipts",final,202)
        result = mutation(receiver,"/inbox/"+generated["id"]+"/review",{"action":"apply","reason":"Cierre de recepción."})
        assert result["result"]["order_state"] == "FULLY_RECEIVED"
        assert mutation(admin,connector_path+"/sandbox/receipts",final,202)["state"] == "APPLIED"
        error(signed_callback({**final,'reference':'ERP-ALTERADO'}),409,'receipt_idempotency_conflict')
        with owner.connect() as db:
            assert db.execute(text("SELECT count(*) FROM goods_receipts WHERE order_id=:id"),{"id":order["id"]}).scalar_one() == 2
            assert db.execute(text("SELECT held FROM budget_commitments WHERE order_id=:id"),{"id":order["id"]}).scalar_one() == 3000
            assert db.execute(text("SELECT count(*) FROM automation_outbox WHERE subject_id=:id"),{"id":order["id"]}).scalar_one() == 2
        trace = expect(admin.get(BASE+"/trace/"+delivered["correlation_id"]))
        assert len(trace["inbox"]) == 2
        assert any(row['action']=='node.completed' and row['execution_id']==execution['id'] for row in trace['workflow'])
        assert sum(event["event_type"] == "purchase.order.issued" for event in trace["events"]) == 1
        assert sum(event["event_type"] == "procurement.receipt.recorded" for event in trace["events"]) == 2

        first.stop()
        second.stop()
        incompatible = order_with(new,quantity="5")
        row = sync_row(admin,incompatible,"PENDING")
        with owner.begin() as db:
            db.execute(text("UPDATE integration_outbox SET prepared=:raw WHERE id=:id"),{"raw":b'{"contract_version":91}',"id":row["id"]})
        spawn("worker-dlq", ["app.integration.worker"])
        rejected = eventually(lambda: sync_row(admin,incompatible,"DEAD"))
        assert rejected["attempt"] == 1 and rejected["result"]["classification"] == "REMOTE_CONTRACT"
        error(admin.post(BASE+"/outbox/"+rejected["id"]+"/review",json={"action":"retry","reason":"Ensayo de contrato."}),
              409,"delivery_retry_unsafe")
        correction_path = "/outbox/" + rejected["id"] + "/corrections"
        inputs = {"mapping_version": 2, "reason": "Reconstrucción desde la orden oficial."}
        error(admin.post(BASE+"/outbox/"+delivered["id"]+"/corrections",json=inputs),409,"correction_unsafe")
        error(auditor.post(BASE+correction_path,json=inputs),403,"forbidden")
        error(foreign.post(BASE+correction_path,json=inputs),404,"delivery_not_found")
        error(admin.post(BASE+correction_path,json=inputs),404,"correction_mapping")
        mapping = mutation(admin,connector_path+"/mappings",
            {"revision":connector["revision"],"fields":schema["default_mapping"]["fields"]},201)
        assert mapping["version"] == 2
        original = expect(admin.get(BASE+"/outbox/"+rejected["id"]))
        proposed = mutation(admin,correction_path,inputs,201)
        assert mutation(admin,correction_path,inputs,201)["id"] == proposed["id"]
        assert proposed["corrected_payload"]["resource_id"] == incompatible["id"]
        review_path = "/corrections/"+proposed["id"]+"/review"
        review_data = {"action":"approve","reason":"Revisión independiente de la orden oficial."}
        error(admin.post(BASE+review_path,json=review_data),403,"forbidden")
        error(foreign.post(BASE+review_path,json=review_data),403,"forbidden")
        normal.stop()
        lost_correction = erp("erp-correction-response-lost","after_commit")
        approved = mutation(auditor,review_path,review_data)
        assert mutation(auditor,review_path,review_data)["id"] == approved["id"]
        lost_correction.exit(74)
        normal = erp("erp-correction-recovered")
        resolved = eventually(lambda: next((entry for entry in order_rows(admin,incompatible)
                              if entry["id"]==proposed["id"] and entry["state"]=="DELIVERED"),None))
        assert resolved["original_id"] == rejected["id"]
        assert resolved["attempt"] >= 2
        assert expect(admin.get(BASE+"/outbox/"+rejected["id"])) == original
        with sqlite3.connect(erp_db) as db:
            assert db.execute("SELECT count(*) FROM orders WHERE order_id=?",(incompatible["id"],)).fetchone()[0] == 1

        status = expect(admin.get(BASE+"/metrics"))
        assert status["success"]["numerator"] == 2 and status["retries"] >= 3
        def parallel_reads(job):
            started = time.perf_counter()
            lane = job % 4
            paths = (BASE+"/metrics",BASE+"/outbox",API+"/purchase-orders/"+order["id"])
            if lane < 3:
                response = admin.get(paths[lane])
            else:
                day = datetime.now(UTC).date().isoformat()
                response = admin.post(API+"/analytics/snapshots",json={"start":day,"end":day,"currency":"USD"},
                                      headers={"Idempotency-Key":str(uuid4())})
            assert response.status_code == (201 if lane==3 else 200), response.text
            if lane==3:
                assert response.json()["counts"]["orders"] == 2
            return round((time.perf_counter()-started)*1000,2)
        began = time.perf_counter()
        with ThreadPoolExecutor(max_workers=4) as pool:
            times = sorted(pool.map(parallel_reads,range(40)))
        print("INTEGRATION_CONCURRENT_READS",{"requests":len(times),"concurrency":4,"errors":0,
              "p50_ms":times[19],"p95_ms":times[37],"max_ms":times[-1],"elapsed_ms":round((time.perf_counter()-began)*1000)})
        entry = mutation(admin,connector_path+"/command",{"revision":mapping["revision"],"action":"revoke"})
        assert entry["revoked"] and entry["state"] == "PAUSED"
        error(signed_callback(final),403,"integration_scope")
        normal.stop()
        app.stop()
        spawn("api-recovered", app_args)
        eventually(lambda: httpx2.get(base + API + "/health").status_code == 200)
        assert expect(admin.get(BASE+"/inbox/"+generated["id"]))["state"] == "APPLIED"
        generated_agents = expect(admin.get(API+"/ai/agents"))
        assert len(generated_agents) == 7
        assert expect(admin.get(API+"/ai/runtime"))["status"] == "AI_RUNTIME_UNAVAILABLE"
