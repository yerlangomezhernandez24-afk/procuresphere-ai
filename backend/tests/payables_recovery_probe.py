"""Exercise AP recovery over HTTP against an isolated Windows rehearsal database."""

import argparse
import json
import os
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

import httpx2
from test_payables import (
    API,
    CASES,
    DOCS,
    INVOICES,
    balance,
    decide,
    detail,
    expect,
    match,
    order_with,
    payload,
    receive,
    validated,
)


def run(mode, port, snapshot):
    accounts = json.loads(Path(os.environ["PROCURE_TEST_DEMO"]).read_text(encoding="utf-8"))
    with ExitStack() as stack:
        def client(alias):
            connection = stack.enter_context(httpx2.Client(base_url=f"http://127.0.0.1:{port}", timeout=20, trust_env=False))
            identity = expect(connection.post(API + "/auth/login", json=accounts[alias], headers={"X-Procure-Login": "1"}))
            connection.headers.update({"X-CSRF-Token": identity["csrf_token"], "X-Organization-ID": identity["active_organization"]})
            return connection

        analyst, finance = client("payables"), client("finance")
        if mode == "prepare":
            order = order_with(client, quantity="30", first="28")
            body, valid = validated(analyst, payload(order, "RECOVERY-030", "30"), xml=True)
            partial = expect(match(analyst, valid))
            pending = detail(analyst, partial)
            assert pending["current_match"]["status"] == "PARTIAL_MATCH"
            case_id = pending["exceptions"][0]["id"]
            expect(receive(client("receiving"), order, ref="RETURN-PROBE", accepted="2", delivered="2"), 201)
            ready = expect(match(analyst, partial))
            request_key = str(uuid4())
            decision = {"version": ready["version"], "decision": "APPROVED_FOR_SIMULATION",
                        "reason": "Revisión independiente con evidencia."}
            with finance.stream("POST", f"{INVOICES}/{ready['id']}/financial-decision", json=decision,
                                headers={"Idempotency-Key": request_key}) as first:
                assert first.status_code == 200
            snapshot.write_text(json.dumps({"record": ready, "key": request_key, "case": case_id,
                                           "source": body["document_id"], "balance": balance(analyst)}), encoding="utf-8")
            print("Reconciliación y decisión persistidas. Se descartó el cuerpo de la respuesta.")
        else:
            old = json.loads(snapshot.read_text(encoding="utf-8"))
            outcome = expect(decide(finance, old["record"], old["key"]))
            restored = detail(analyst, old["record"])
            assert outcome["state"] == restored["invoice"]["status"] == "SIMULATED_READY"
            assert restored["document"]["id"] == old["source"] and restored["document"]["status"] == "VERIFIED"
            assert restored["current_match"]["status"] == "MATCHED"
            assert len(restored["current_match"]["result"]["lines"][0]["receipt_ids"]) == 2
            assert restored["exceptions"][0]["state"] == "RESOLVED"
            assert len(restored["decisions"]) == 1 and restored["decisions"][0]["correlation_id"] == outcome["correlation_id"]
            assert len(expect(analyst.get(f"{CASES}/{old['case']}/activity"))) == 2
            assert analyst.get(f"{DOCS}/{old['source']}/download").content
            assert tuple(old["balance"]) == balance(analyst)
            print("Original, conciliación, excepción, decisión, saldo y replay de la misma correlación verificados.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("prepare", "verify"))
    parser.add_argument("port", type=int)
    parser.add_argument("snapshot", type=Path)
    values = parser.parse_args()
    run(values.mode, values.port, values.snapshot)
