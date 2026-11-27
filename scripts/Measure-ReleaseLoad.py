"""Bounded Windows workload for an owned ProcureSphere sandbox session."""
import argparse
import ctypes
import json
import os
import statistics
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Lock
from time import monotonic, perf_counter, sleep
from uuid import uuid4

import httpx2
from app.enterprise.db import engine_for
from sqlalchemy import text
from sqlalchemy.engine import make_url
from test_payables import match, order_with, payload, validated
from test_sourcing import receive

API = "/api/v1"
HUB = API + "/integration"
ANA = API + "/analytics"
ROOM = 1024**3


class Memory(ctypes.Structure):
    _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
        (name, ctypes.c_ulonglong) for name in ("total", "free", "page", "page_free", "virt", "virt_free", "extra")
    ]


def memory_status():
    data = Memory()
    data.length = ctypes.sizeof(data)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(data)):
        raise RuntimeError("No se pudo inspeccionar el estado de memoria.")
    return {"ram_available": data.free, "ram_load_pct": data.load}


def cpu_totals():
    idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
        raise RuntimeError("No se pudo inspeccionar la CPU.")
    return idle.value, kernel.value + user.value


def require(reply, status):
    if reply.status_code != status:
        raise RuntimeError(f"{reply.request.method} {reply.request.url.path}: {reply.status_code}")
    return reply.json()


def summarize(values):
    sorted_values = sorted(values)
    n = len(values)
    if not n:
        return {}
    def rank(q):
        return sorted_values[min(n-1, max(0, (n*q+99)//100-1))]
    return {"n": n, "p50_ms": round(statistics.median(sorted_values), 2),
            "p95_ms": round(rank(95),2), "p99_ms": round(rank(99),2) if n>=100 else None,
            "max_ms": round(sorted_values[-1],2)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--minutes", type=int, default=30)
    parser.add_argument("--stage-seconds", type=int, default=12)
    args = parser.parse_args()
    assert 18370 <= args.port <= 18399 and 1 <= args.minutes <= 60 and 4 <= args.stage_seconds <= 90
    minimum = memory_status()["ram_available"]
    assert minimum >= ROOM, "La memoria disponible es menor que 1 GiB."
    owner_url = os.environ["PROCURE_RELEASE_LOAD_OWNER_URL"]
    identifier = os.environ["PROCURE_RELEASE_LOAD_SESSION"]
    assert len(identifier) == 12 and all(x in "0123456789abcdef" for x in identifier)
    assert make_url(owner_url).database == "procuresphere_test_" + identifier
    profile = Path(os.environ.get("PROCURE_POSTGRES_HOME") or Path(os.environ["LOCALAPPDATA"]) / "ProcureSphereAI")
    local = profile / "integration" / identifier
    accounts = json.loads((local/"accounts.json").read_text(encoding="utf-8"))
    base = f"http://127.0.0.1:{args.port}"
    engine = engine_for(owner_url)
    stop = Event()
    result_lock = Lock()
    totals = Counter()
    error_routes = Counter()
    latencies = {}
    created_orders = []
    business_notes = []
    samples = []
    last_idle,last_cpu = cpu_totals()
    snapshot = ""
    report = ""
    day = datetime.now(UTC).date().isoformat()
    roles = ("admin","auditor","requester","approver","budget","procurement","receiving","payables","finance","reviewer")
    try:
        with ExitStack() as stack:
            def client(role):
                service = stack.enter_context(httpx2.Client(base_url=base, timeout=10, trust_env=False))
                name = require(service.post(API+"/auth/login",json=accounts[role],headers={"X-Procure-Login":"1"}),200)
                service.headers["X-CSRF-Token"] = name["csrf_token"]
                return service
            business = {role:client(role) for role in (*roles,"vendor_atlas")}
            users = [(roles[i%len(roles)],client(roles[i%len(roles)])) for i in range(20)]
            admin = business["admin"]
            candidate = require(admin.get(API+"/status"),200)["version"]
            conn = require(admin.post(HUB+"/connectors",json={"name":"Carga sintética","max_attempts":4}),201)
            connector = HUB+"/connectors/"+conn["id"]
            response = require(admin.post(connector+"/command",json={"revision":1,"action":"test"}),200)
            assert response["last_test_result"] == "OK"
            require(admin.post(connector+"/command",json={"revision":response["revision"],"action":"activate"}),200)

            def entity(name, path, body=None):
                return require(admin.get(path) if body is None else admin.post(
                    path,json=body,headers={"Idempotency-Key":str(uuid4())}),200 if body is None else 201)

            def close_cycle(number, *, external=False):
                nonlocal snapshot, report
                start = perf_counter()
                order = order_with(lambda role:business[role],quantity="3")
                if external:
                    end = monotonic()+15
                    while monotonic()<end:
                        deliveries = entity("outbox",HUB+"/outbox?resource="+order["id"])["items"]
                        if deliveries and deliveries[0]["state"]=="DELIVERED":
                            break
                        sleep(.2)
                    else:
                        raise RuntimeError("La orden no confirmó transporte.")
                    data = {"id":str(uuid4()),"order_id":order["id"],"correlation_id":deliveries[0]["correlation_id"],
                            "contract_version":1,"occurred_at":datetime.now(UTC).isoformat(),"reference":f"CARGA-ERP-{number}",
                            "lines":[{"position":1,"delivered":"3","accepted":"3","rejected":"0"}]}
                    inbox = require(admin.post(connector+"/sandbox/receipts",json=data),202)
                    require(business["receiving"].post(HUB+"/inbox/"+inbox["id"]+"/review",
                        json={"action":"apply","reason":"Recepción sintética de calidad."}),200)
                else:
                    require(receive(business["receiving"],order,ref=f"CARGA-{number}",accepted="3",delivered="3"),201)
                _, invoice = validated(business["payables"],payload(order,f"CARGA-FACT-{number}",qty="3"))
                status = require(match(business["payables"],invoice),200)
                assert status["state"] == "REVIEW_PENDING"
                new = entity("snapshot",ANA+"/snapshots",{"start":day,"end":day,"currency":"USD"})
                artifact = entity("report",ANA+"/reports",{"snapshot_id":new["id"],"kind":"process","format":"json"})
                entity("graph",ANA+"/snapshots/"+new["id"]+"/process")
                assert admin.get(ANA+"/exports/"+artifact["id"]+"/file").status_code==200
                with result_lock:
                    created_orders.append(order["id"])
                    snapshot,report=new["id"],artifact["id"]
                    business_notes.append({"cycle":number,"external_receipt":external,"wall_ms":round((perf_counter()-start)*1000)})

            def load_line(person, stage, deadline):
                role, api = person
                counter = 0
                while monotonic()<deadline and not stop.is_set():
                    with result_lock:
                        order = created_orders[-1]
                        snap, exp = snapshot, report
                    paths = [API+"/dashboard"]
                    if role not in {"requester","budget"}:
                        paths.extend([API+"/suppliers?limit=15",API+"/purchase-orders/"+order])
                    if role in {"admin","auditor"}:
                        paths.extend([HUB+"/metrics", ANA+"/snapshots/"+snap+"/overview",
                                      ANA+"/snapshots/"+snap+"/process",ANA+"/exports/"+exp+"/file"])
                    path = paths[counter%len(paths)]
                    counter += 1
                    born = perf_counter()
                    try:
                        code = api.get(path).status_code
                    except httpx2.TransportError:
                        code = 0
                    with result_lock:
                        totals[(stage,code)] += 1
                        latencies.setdefault(stage,[]).append((perf_counter()-born)*1000)
                        if code!=200:
                            error_routes[(code,path.split("?")[0])] += 1
                            failures = sum(count for (phase,status),count in totals.items() if phase==stage and status!=200)
                            if failures>=8:
                                stop.set()
                    stop.wait(.55 if stage!="sustained" else 1.2)

            def inspect():
                nonlocal last_idle,last_cpu
                idle,cpu = cpu_totals()
                usage = round((1-(idle-last_idle)/max(1,cpu-last_cpu))*100,2)
                last_idle,last_cpu = idle,cpu
                with engine.connect() as db:
                    activity = db.execute(text("""SELECT count(*) AS connections,count(*) FILTER(WHERE wait_event_type='Lock') AS waits
                        FROM pg_stat_activity WHERE datname=current_database()""")).mappings().one()
                    facts = db.execute(text("""SELECT deadlocks FROM pg_stat_database WHERE datname=current_database()""")).scalar_one()
                    depth = db.execute(text("""SELECT count(*) FROM integration_outbox WHERE state IN ('PENDING','LEASED','RETRY')""")).scalar_one()
                return {**memory_status(),**dict(activity),"deadlocks":facts,"queue_depth":depth,"cpu_pct":usage}

            close_cycle(0,external=True)
            print(json.dumps({"status":"started","version":candidate,"target_minutes":args.minutes,"stages":[1,5,10,20]}),flush=True)
            timebase = monotonic()
            started_stage = {}
            for count in (1,5,10,20):
                stage = f"stage_{count}"
                start = monotonic()
                with ThreadPoolExecutor(max_workers=count) as group:
                    jobs = [group.submit(load_line, person, stage, start+args.stage_seconds) for person in users[:count]]
                    for job in jobs:
                        job.result()
                started_stage[stage] = monotonic()-start
                reading = inspect()
                samples.append(reading)
                if reading["ram_available"] < ROOM:
                    stop.set()
                if stop.is_set():
                    break
            start = monotonic()
            end = start+args.minutes*60
            if not stop.is_set():
                with ThreadPoolExecutor(max_workers=5) as group:
                    jobs = [group.submit(load_line,person,"sustained",end) for person in users[:5]]
                    next_write = monotonic()+45
                    number = 1
                    while monotonic()<end and not stop.wait(min(8,max(0,end-monotonic()))):
                        reading=inspect()
                        samples.append(reading)
                        if reading["ram_available"]<ROOM:
                            stop.set()
                            break
                        if monotonic()>=next_write and end-monotonic()>=12 and number<=12:
                            close_cycle(number,external=number%3==0)
                            number += 1
                            next_write = monotonic()+135
                        if len(samples)%7==0:
                            print(json.dumps({"status":"progress","seconds":int(monotonic()-start),"cycles":len(created_orders),
                                              "connection_sample":reading}),flush=True)
                    for job in jobs:
                        job.result()
            started_stage["sustained"] = monotonic()-start
            with engine.connect() as db:
                result = db.execute(text("""SELECT
                    (SELECT count(*) FROM purchase_orders) AS orders,
                    (SELECT count(*) FROM goods_receipts) AS receipts,
                    (SELECT count(*) FROM purchase_order_lines WHERE accepted<>quantity OR rejected<>0) AS bad_lines,
                    (SELECT count(*) FROM budget_commitments WHERE held<>original) AS bad_commitments,
                    (SELECT count(*) FROM budgets WHERE reserved<committed OR reserved>allocated) AS bad_budgets,
                    (SELECT count(*) FROM integration_outbox WHERE state='DELIVERED') AS delivered,
                    (SELECT count(*) FROM integration_outbox WHERE state<>'DELIVERED') AS not_delivered,
                    (SELECT count(*) FROM integration_inbox WHERE state='APPLIED') AS external_receipts,
                    (SELECT count(*) FROM ap_invoices WHERE status='REVIEW_PENDING') AS invoices_review
                """)).mappings().one()
            good = result["orders"]==result["receipts"]==result["delivered"]==result["invoices_review"]==len(created_orders)
            good = good and all(not result[k] for k in ("bad_lines","bad_commitments","bad_budgets","not_delivered"))
            summary = {"status":"finished","version":candidate,"duration_sec":round(monotonic()-timebase,1),
                       "sustained_sec":round(started_stage["sustained"],1),"states":dict(result),"invariants":good,
                       "stopped_early":stop.is_set(),"operations":business_notes,"samples":samples,
                       "rates":{stage:{**summarize(values),"seconds":round(started_stage[stage],1),
                                       "throughput":round(len(values)/started_stage[stage],2)}
                                for stage,values in latencies.items()},
                       "responses":{f"{stage}/{code}":count for (stage,code),count in totals.items()},
                       "errors":[{"code":code,"path":path,"count":count} for (code,path),count in error_routes.items()]}
            print(json.dumps(summary,ensure_ascii=False), flush=True)
            assert good and not stop.is_set() and not error_routes
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
