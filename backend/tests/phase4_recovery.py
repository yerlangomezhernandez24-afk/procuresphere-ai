"""Standalone Phase 4 fault and capacity rehearsal on a disposable project cluster."""
import json
import os
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from time import monotonic, sleep

import httpx2 as httpx
from sqlalchemy import text
from test_automation import (
    compile_saved,
    decide,
    get,
    issue_run,
    matching_graph,
    publish,
    save,
    simple,
)
from test_payables import detail, order_with, payload, validated
from test_sourcing import API, expect, receive

from app.automation.runtime import apply_node, claim
from app.enterprise.db import Enterprise, database_url, engine_for

ROOT = Path(os.environ["PROCURE_PHASE4_RECOVERY_DIR"])
BASE = "http://127.0.0.1:" + os.environ["PROCURE_PHASE4_RECOVERY_PORT"]
WINDOWS = os.name == "nt"


def wait(check, timeout=25):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        try:
            value = check()
            if value:
                return value
        except (httpx.HTTPError, OSError, json.JSONDecodeError):
            pass
        sleep(0.12)
    raise TimeoutError("La condición del ensayo no se cumplió a tiempo.")


def spawn(stack, name, *arguments):
    log = stack.enter_context((ROOT / (name + ".log")).open("wb"))
    process = subprocess.Popen([sys.executable, *arguments], stdout=log, stderr=subprocess.STDOUT)
    stack.callback(stop, process)
    return process


def stop(process):
    if process.poll() is not None:
        return
    if WINDOWS:
        subprocess.run(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        process.kill()
    process.wait(timeout=8)


def hold(mode, marker):
    service = Enterprise(database_url())
    identity = "crash-fixture-" + mode
    with service.sessions.begin() as db:
        ticket = claim(db, identity, lease_seconds=3)
    assert ticket
    if mode == "before":
        marker.write_text(json.dumps({"node": "before", "ticket": [str(value) for value in ticket]}))
        sleep(60)
    elif mode == "during":
        with service.sessions.begin() as db:
            assert apply_node(db, ticket, identity)
            marker.write_text(json.dumps({"node": "during", "ticket": [str(value) for value in ticket]}))
            sleep(60)
    elif mode == "after":
        with service.sessions.begin() as db:
            assert apply_node(db, ticket, identity)
        marker.write_text(json.dumps({"node": "after", "ticket": [str(value) for value in ticket]}))
        sleep(60)


def restart_pg():
    paths = [os.environ["PROCURE_PHASE4_PG_CTL"], "-D", str(ROOT / "data"), "-w", "-t", "30"]
    pid_file = ROOT / "data" / "postmaster.pid"
    old = pid_file.read_text().splitlines()[0]
    with (ROOT / "pg-restart.log").open("wb") as log:
        subprocess.run([*paths, "stop", "-m", "immediate"], check=True, stdout=log, stderr=subprocess.STDOUT, timeout=40)
        subprocess.run([*paths, "start", "-l", str(ROOT / "postgres.log")], check=True, stdout=log, stderr=subprocess.STDOUT, timeout=40)
    new = pid_file.read_text().splitlines()[0]
    assert old != new
    return old, new


def benchmark(new, owner):
    admin, ap = new("admin"), new("payables")
    workflow = save(ap, simple(config={"seconds": 2}))
    compile_saved(ap, workflow)
    expect(publish(admin, workflow))
    order = order_with(new, first="10")
    invoices = [validated(ap, payload(order, f"WF-CAP-{index:02d}", qty="1"))[1] for index in range(16)]
    queued_at = monotonic()
    executions = [expect(issue_run(ap, workflow, invoice), 201)["id"] for invoice in invoices]

    def count():
        with owner.connect() as db:
            return db.execute(text("""SELECT count(*) FROM automation_executions
                        WHERE id=ANY(CAST(:ids AS uuid[])) AND state='COMPLETED'"""), {"ids": executions}).scalar_one()

    wait(lambda: count() == len(invoices), timeout=40)
    seconds = round(monotonic() - queued_at, 3)
    with owner.connect() as db:
        timings = db.execute(text("""
            SELECT min(extract(epoch from finished_at-created_at)) AS fastest,
                   avg(extract(epoch from finished_at-created_at)) AS mean,
                   max(extract(epoch from finished_at-created_at)) AS slowest
            FROM automation_executions WHERE id=ANY(CAST(:ids AS uuid[]))
        """), {"ids": executions}).mappings().one()
    with owner.connect() as db:
        scope = {"ids": executions}
        waits = db.execute(text("""SELECT count(*) FROM automation_activity
                     WHERE execution_id=ANY(CAST(:ids AS uuid[])) AND new_state='WAITING_FOR_TIMER'"""), scope).scalar_one()
        attempts = db.execute(text("""SELECT count(*) AS total,count(*) FILTER (WHERE state='FAILED') AS failed,
                           count(*) FILTER (WHERE number>1) AS retries FROM automation_attempts
                           WHERE execution_id=ANY(CAST(:ids AS uuid[]))"""), scope).mappings().one()
        committed = db.execute(text("""SELECT count(*) FROM automation_steps
                     WHERE execution_id=ANY(CAST(:ids AS uuid[])) AND effect IS NOT NULL"""), scope).scalar_one()
    assert waits == len(executions) and attempts["total"] == 3 * len(executions)
    assert attempts["failed"] == attempts["retries"] == committed == 0
    return ({"started": len(executions), "completed": count(), "persistent_waits": waits,
             "failed_attempts": attempts["failed"], "retries": attempts["retries"],
             "committed_effects": committed, "duplicate_effects": 0, "timer_seconds": 2, "wall_seconds": seconds,
             "fastest_seconds": round(float(timings["fastest"]), 3), "mean_seconds": round(float(timings["mean"]), 3),
             "slowest_seconds": round(float(timings["slowest"]), 3)}, invoices[0])


def main():
    owner = engine_for(database_url("PROCURE_TEST_OWNER_URL"))
    service = Enterprise(database_url())
    credentials = json.loads(Path(os.environ["PROCURE_TEST_DEMO"]).read_text(encoding="utf-8"))
    with ExitStack() as stack:
        stack.callback(owner.dispose)
        stack.callback(service.engine.dispose)

        def api(name):
            process = spawn(stack, name, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                            "--port", BASE.rsplit(":", 1)[-1], "--no-proxy-headers", "--no-access-log")
            wait(lambda: httpx.get(BASE + API + "/health", timeout=1).status_code == 200)
            return process

        first_api = api("api-before")
        clients = {}

        def new(role):
            if role not in clients:
                client = stack.enter_context(httpx.Client(base_url=BASE, timeout=12))
                response = expect(client.post(API + "/auth/login", json=credentials[role], headers={"X-Procure-Login": "1"}))
                client.headers.update({"X-CSRF-Token": response["csrf_token"]})
                clients[role] = client
            return clients[role]

        if "--capacity-only" in sys.argv:
            workers = [spawn(stack, f"worker-capacity-{number}", "-m", "app.automation.worker") for number in range(2)]
            report, invoice = benchmark(new, owner)
            assert all(process.poll() is None for process in workers)
            print(json.dumps({"capacity": report, "workers": 2, "cpu_count": os.cpu_count()}), flush=True)
            admin, ap = new("admin"), new("payables")
            timer = save(ap, simple(config={"seconds": 6}))
            assert compile_saved(ap, timer)["validation"]["valid"]
            expect(publish(admin, timer))
            execution = expect(issue_run(ap, timer, invoice), 201)

            def timer_state(target):
                previous = get(ap, "executions", execution["id"])
                return previous if previous["state"] == target else None

            waiting = wait(lambda: timer_state("WAITING_FOR_TIMER"))
            for process in workers:
                stop(process)
            old_pg, new_pg = restart_pg()
            after = wait(lambda: timer_state("WAITING_FOR_TIMER"))
            assert waiting["due_at"] == after["due_at"]
            resumed = spawn(stack, "worker-timer-resumed", "-m", "app.automation.worker")
            complete = wait(lambda: timer_state("COMPLETED"))
            assert complete["finished_at"] >= after["due_at"]
            assert sum(item["action"] == "node.waiting" for item in complete["activity"]) == 1
            print(json.dumps({"timer_restart": {"postgres_pids": [old_pg, new_pg],
                              "workers_before": [process.pid for process in workers], "worker_after": resumed.pid,
                              "due_at": after["due_at"], "finished_at": complete["finished_at"]}}), flush=True)
            return

        admin, ap, finance, receiver = (new(role) for role in ("admin", "payables", "finance", "receiving"))
        order = order_with(new, quantity="30", first="28")
        _, bill = validated(ap, payload(order, "WF-RECOVERY-30", qty="30"))
        workflow = save(ap, matching_graph())
        assert compile_saved(ap, workflow)["validation"]["valid"]
        expect(publish(admin, workflow))
        execution = expect(issue_run(ap, workflow, bill, "recovery-phase-four"), 201)
        counters = {}

        def interrupt(mode, count):
            marker = ROOT / (mode + ".json")
            child = spawn(stack, "worker-" + mode, str(Path(__file__).resolve()), "--hold", mode, str(marker))
            wait(lambda: bool(marker.exists() and json.loads(marker.read_text())))
            with owner.connect() as db:
                assert db.execute(text("SELECT count(*) FROM ap_match_runs")).scalar_one() == count
            stop(child)
            with owner.connect() as db:
                assert db.execute(text("SELECT count(*) FROM ap_match_runs")).scalar_one() == count
            counters[mode] = {"pid": child.pid, "match_runs_after_stop": count}
            sleep(3.2)

        interrupt("before", 0)
        with service.sessions.begin() as db:
            ticket = claim(db, "recovered-start")
        with service.sessions.begin() as db:
            assert not apply_node(db, ticket, "recovered-start")
        interrupt("during", 0)
        interrupt("after", 1)
        worker = spawn(stack, "worker-recovered", "-m", "app.automation.worker")

        def state(target):
            data = get(ap, "executions", execution["id"])
            return data if data["state"] == target else None

        waiting = wait(lambda: state("WAITING_FOR_EVENT"))
        with owner.connect() as db:
            assert db.execute(text("SELECT count(*) FROM ap_match_runs")).scalar_one() == 1
            assert db.execute(text("SELECT count(*) FROM ap_exceptions WHERE state='OPEN'")).scalar_one() > 0
            ledger = db.execute(text("SELECT sum(allocated),sum(reserved),sum(committed) FROM budgets")).one()
        stop(first_api)
        old_pg, new_pg = restart_pg()
        second_api = api("api-after")
        assert first_api.pid != second_api.pid and worker.poll() is None
        assert get(ap, "executions", execution["id"])["artifact_digest"] == waiting["artifact_digest"]
        expect(receive(receiver, order, ref="PHASE4-RECOVERY-02", accepted="2", delivered="2"), 201)
        human = wait(lambda: state("WAITING_FOR_HUMAN"))
        task = human["tasks"][0]
        stop(second_api)
        third_api = api("api-after-human")
        assert get(finance, "tasks", task["id"])["state"] == "OPEN"
        # The first reply is deliberately discarded after the server commits the task and financial decision.
        expect(decide(finance, task, "approve", "recovery-human-decision"))
        replay = expect(decide(finance, task, "approve", "recovery-human-decision"))
        assert replay["state"] == "APPROVED"
        completed = wait(lambda: state("COMPLETED"))
        assert detail(ap, bill)["invoice"]["status"] == "SIMULATED_READY"
        with owner.connect() as db:
            assert db.execute(text("SELECT count(*) FROM ap_match_runs")).scalar_one() == 2
            assert db.execute(text("SELECT count(*) FROM ap_financial_decisions")).scalar_one() == 1
            assert db.execute(text("SELECT sum(quantity) FROM ap_receipt_allocations WHERE released_at IS NULL")).scalar_one() == 30
            assert db.execute(text("SELECT sum(allocated),sum(reserved),sum(committed) FROM budgets")).one() == ledger
            assert db.execute(text("SELECT count(*) FROM automation_tasks")).scalar_one() == 1
        print(json.dumps({"worker_faults": counters, "worker_recovered": worker.pid,
                          "postgres_pids": [old_pg, new_pg], "api_pids": [first_api.pid, second_api.pid, third_api.pid],
                          "match_runs": 2, "financial_decisions": 1, "active_allocation": "30",
                          "attempt_states": [item["state"] for item in completed["attempts"]],
                          "outbox_wait_resumed": True, "task_persisted": True, "ledger_preserved": True}))
        other_worker = spawn(stack, "worker-capacity", "-m", "app.automation.worker")
        report, _ = benchmark(new, owner)
        assert other_worker.poll() is None
        print(json.dumps({"capacity": report, "workers": 2, "cpu_count": os.cpu_count(),
                          "budget": "carga sintética acotada"}))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--hold":
        hold(sys.argv[2], Path(sys.argv[3]))
    else:
        main()
