"""Real worker termination around an atomic AI proposal transaction."""
import json
import os
import sys
from contextlib import ExitStack
from pathlib import Path
from time import monotonic, sleep

import httpx2 as httpx
from phase4_recovery import BASE, ROOT, spawn, stop, wait
from sqlalchemy import text
from sqlalchemy.engine import make_url
from test_intelligence import AI, TestAdapter, current, promoted, start
from test_payables import detail, key, order_with, payload, validated
from test_sourcing import API, PACIFIC, error, expect

from app.enterprise.db import Enterprise, database_url, engine_for
from app.intelligence.worker import work_once


def child(mode, file):
    service = Enterprise(database_url())

    def pause(entry):
        mark = file.with_suffix(".tmp")
        mark.write_text(json.dumps({"run_id": str(entry["id"]), "pid": os.getpid(), "point": mode}))
        mark.replace(file)
        sleep(100)

    try:
        hooks = {mode + "_commit": pause} if mode in {"before", "after"} else {}
        deadline = monotonic() + 82
        while monotonic() < deadline:
            did_work = work_once(service, f"phase51-{mode}-{os.getpid()}", TestAdapter(), **hooks)
            if mode == "poll" and did_work:
                continue
            sleep(0.2)
    finally:
        service.engine.dispose()


def main():
    url = make_url(database_url("PROCURE_TEST_OWNER_URL"))
    assert url.host == "127.0.0.1" and url.database.startswith("procuresphere_test_")
    owner = engine_for(url)
    credentials = json.loads(Path(os.environ["PROCURE_TEST_DEMO"]).read_text(encoding="utf-8"))
    with ExitStack() as stack:
        stack.callback(owner.dispose)

        def api(name):
            server = spawn(stack, name, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                           "--port", BASE.rsplit(":", 1)[-1], "--no-proxy-headers", "--no-access-log")
            wait(lambda: httpx.get(BASE + API + "/health", timeout=1).status_code == 200)
            return server

        def new(role, org=None):
            client = stack.enter_context(httpx.Client(base_url=BASE, timeout=15))
            response = expect(client.post(API + "/auth/login", json=credentials[role], headers={"X-Procure-Login": "1"}))
            client.headers["X-CSRF-Token"] = response["csrf_token"]
            if org:
                client.headers["X-Organization-ID"] = org
            return client

        def worker(mode):
            marker = ROOT / (mode + ".json")
            process = spawn(stack, "worker-" + mode, str(Path(__file__).resolve()), "--child", mode, str(marker))
            return process, marker

        def db_state(entry):
            with owner.connect() as db:
                return dict(db.execute(text("""SELECT r.state,r.attempts,r.lease_until, p.id AS proposal,p.version
                    FROM ai_runs r LEFT JOIN ai_proposals p ON p.org_id=r.org_id AND p.run_id=r.id
                    WHERE r.id=:id"""), {"id": entry["id"]}).mappings().one())

        def terminal(entry):
            result = current(ap, entry)
            return result if result["state"] == "WAITING_REVIEW" else None

        first_api = api("api-first")
        ap, finance, other = new("payables"), new("finance"), new("finance", PACIFIC)
        promoted(owner, expect(ap.get(API + "/auth/me"))["active_organization"])
        order = order_with(new, quantity="30", first="28")
        _, invoice = validated(ap, payload(order, "PH51-WORKER-30", qty="30"))
        before_match = detail(ap, invoice)
        expect(ap.post(API + "/invoices/" + invoice["id"] + "/match", headers=key(),
                       json={"version": before_match["invoice"]["version"]}))
        financial_snapshot = detail(ap, invoice)
        assert financial_snapshot["invoice"]["status"] == "EXCEPTION_REQUIRED"

        entry_a = expect(start(ap, "reconciliation", resource=invoice["id"], tag="phase51-before"), 202)
        first, marker = worker("before")
        proof_a = wait(lambda: json.loads(marker.read_text()) if marker.exists() else None)
        assert proof_a["run_id"] == entry_a["id"] and first.poll() is None
        assert db_state(entry_a)["proposal"] is None
        stop(first)
        frozen_a = db_state(entry_a)
        assert frozen_a["state"] == "RUNNING" and frozen_a["proposal"] is None and frozen_a["attempts"] == 1
        competing, _ = worker("poll")
        sleep(3)
        assert competing.poll() is None and db_state(entry_a) == frozen_a
        recovered_a = wait(lambda: terminal(entry_a), timeout=65)
        assert recovered_a["attempts"] == 2 and recovered_a["proposal"]["state"] == "OPEN"
        assert any(x["action"] == "run.started" and x["detail"]["recovered"] for x in recovered_a["events"])
        assert sum(x["action"] == "run.finished" for x in recovered_a["events"]) == 1
        assert recovered_a["result"]["facts"]["missing_receipt"][0]["missing"] == "2"
        stop(competing)

        entry_b = expect(start(ap, "reconciliation", resource=invoice["id"], tag="phase51-after"), 202)
        second, marker = worker("after")
        proof_b = wait(lambda: json.loads(marker.read_text()) if marker.exists() else None)
        assert proof_b["run_id"] == entry_b["id"] and second.poll() is None
        committed = current(ap, entry_b)
        assert committed["state"] == "WAITING_REVIEW" and committed["proposal"]["state"] == "OPEN"
        stop(second)
        restarted, _ = worker("poll")
        replay = expect(start(ap, "reconciliation", resource=invoice["id"], tag="phase51-after"), 202)
        assert replay == committed and replay["attempts"] == 1
        assert replay["correlation_id"] == entry_b["correlation_id"]

        stop(first_api)
        second_api = api("api-restarted")
        assert first_api.pid != second_api.pid and restarted.poll() is None
        assert current(finance, entry_b) == committed
        proposal_url = AI + "/proposals/" + committed["proposal"]["id"] + "/decision"
        decision = {"version": 1, "state": "APPROVED", "reason": "La recomendación conserva la excepción."}
        error(ap.post(proposal_url, json=decision, headers=key()), 403, "forbidden")
        error(other.post(proposal_url, json=decision, headers=key()), 403, "organization_forbidden")
        header = key("phase51-review")
        reviewed = expect(finance.post(proposal_url, json=decision, headers=header))
        assert reviewed == expect(finance.post(proposal_url, json=decision, headers=header))
        assert reviewed["state"] == "APPROVED" and reviewed["version"] == 2
        after = current(ap, entry_b)
        assert sum(x["action"] == "proposal.reviewed" for x in after["events"]) == 1
        assert sum(x["action"] == "run.finished" for x in after["events"]) == 1
        assert detail(ap, invoice) == financial_snapshot
        with owner.connect() as db:
            groups = db.execute(text("SELECT count(*) FROM ai_proposals GROUP BY org_id,run_id")).scalars().all()
            assert groups == [1, 1]
            assert db.execute(text("SELECT count(*) FROM ap_financial_decisions")).scalar_one() == 0

        data = {"before": {**proof_a, "proposal_after_kill": None, "recovery_worker": competing.pid,
                           "attempts": recovered_a["attempts"], "lease_until": frozen_a["lease_until"].isoformat(),
                           "proposal": recovered_a["proposal"]["id"]},
                "after": {**proof_b, "restart_worker": restarted.pid, "attempts": replay["attempts"],
                          "proposal": reviewed["id"], "correlation": replay["correlation_id"]},
                "human": {"api_pids": [first_api.pid, second_api.pid], "proposal_version": reviewed["version"],
                          "idempotent_review": True, "foreign_review_denied": True},
                "proposals_per_run": groups, "financial_decisions": 0, "financial_snapshot_preserved": True,
                "model": "test adapter for reproducible proposal boundaries"}
        (ROOT / "report.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
        print(json.dumps(data), flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--child":
        child(sys.argv[2], Path(sys.argv[3]))
    else:
        main()
