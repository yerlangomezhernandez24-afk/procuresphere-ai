"""Verify an isolated order across a real API and PostgreSQL restart."""

import argparse
import json
import os
from contextlib import ExitStack
from pathlib import Path
from uuid import uuid4

import httpx2
from sqlalchemy import text
from test_sourcing import (
    API,
    LEDGER,
    ORDERS,
    PORTAL,
    RFQS,
    awarded,
    balance,
    expect,
    issue,
    order_for,
    receive,
)

from app.enterprise.db import engine_for


def run(mode: str, port: int, state_path: Path):
    origin = f"http://127.0.0.1:{port}"
    accounts = json.loads(Path(os.environ["PROCURE_TEST_DEMO"]).read_text(encoding="utf-8"))
    with ExitStack() as clients:
        def session(alias):
            client = clients.enter_context(httpx2.Client(base_url=origin, timeout=20, trust_env=False))
            identity = expect(client.post(API + "/auth/login", json=accounts[alias], headers={"X-Procure-Login": "1"}))
            client.headers.update({"X-CSRF-Token": identity["csrf_token"], "X-Organization-ID": identity["active_organization"]})
            return client

        buyer = session("procurement")
        if mode == "prepare":
            award, rfq = awarded(session)
            approved = order_for(session, award)
            key = str(uuid4())
            # Close the stream without consuming the committed result payload.
            with buyer.stream("POST", f"{ORDERS}/{approved['id']}/lifecycle/issue",
                              json={"version": approved["version"]}, headers={"Idempotency-Key": key}) as reply:
                assert reply.status_code == 200
            detail = expect(buyer.get(ORDERS + "/" + approved["id"]))
            partial = expect(receive(buyer, detail["order"], accepted="4", delivered="4"), 201)
            state_path.write_text(json.dumps({"approved": approved, "partial": partial, "key": key, "rfq": rfq["id"], "award": award["id"]}),
                                  encoding="utf-8")
            print("Orden emitida, respuesta descartada y recepción parcial registrada.")
            return

        state = json.loads(state_path.read_text(encoding="utf-8"))
        approved, partial = state["approved"], state["partial"]
        id = approved["id"]
        vendor = session("vendor_atlas")
        quotes = expect(vendor.get(f"{PORTAL}/rfqs/{state['rfq']}/quotations"))["items"]
        assert len(quotes) == 1 and quotes[0]["state"] == "SELECTED"
        workspace = expect(buyer.get(f"{RFQS}/{state['rfq']}"))
        assert workspace["rfq"]["state"] == "AWARDED"
        assert workspace["award"]["state"] == "CONFIRMED"
        assert workspace["award"]["id"] == state["award"] and workspace["award"]["quote_id"] == quotes[0]["id"]
        detail = expect(buyer.get(ORDERS + "/" + id))
        assert detail["order"]["state"] == "PARTIALLY_RECEIVED" and detail["order"]["award_id"] == state["award"]
        assert detail["lines"][0]["accepted"] == "4.000" and detail["lines"][0]["pending"] == "6.000"
        assert len(detail["receipts"]) == 1 and detail["receipts"][0]["id"] == partial["receipt_id"]
        previous = expect(issue(buyer, approved, state["key"]))
        assert previous["state"] == "ISSUED" and previous["version"] == approved["version"] + 1
        movements = expect(buyer.get(LEDGER + "/" + id + "/movements"))
        assert len(movements) == 1 and movements[0]["correlation_id"] == previous["correlation_id"]
        emission_events = [event for event in detail["history"] if event["action"] == "order.issue"]
        assert len(emission_events) == 1 and emission_events[0]["correlation_id"] == previous["correlation_id"]
        assert balance(buyer) == ("0.00", "5000.00", "5000.00")
        assert expect(buyer.get(ORDERS + "/" + id)) == detail
        print("Oferta, adjudicación, orden, recepción, saldos, auditoría e idempotencia preservados tras reiniciar API y PostgreSQL.")
        record_plans(buyer.headers["X-Organization-ID"], id)


def record_plans(org: str, order_id: str):
    queries = {
        "supplier_directory": "SELECT id FROM suppliers WHERE org_id=:org AND state='ACTIVE' ORDER BY legal_name,id LIMIT 40",
        "purchase_orders": "SELECT id FROM purchase_orders WHERE org_id=:org AND state='PARTIALLY_RECEIVED' ORDER BY expected_on,id LIMIT 40",
        "goods_receipts": "SELECT id FROM goods_receipts WHERE org_id=:org AND order_id=:order ORDER BY received_at,id",
        "budget_movements": "SELECT kind FROM budget_movements WHERE org_id=:org AND order_id=:order ORDER BY occurred_at,id",
    }
    engine = engine_for(os.environ["PROCURE_DATABASE_URL"])
    try:
        with engine.connect() as db:
            for name, query in queries.items():
                plan = db.execute(text("EXPLAIN (ANALYZE, BUFFERS, TIMING OFF, FORMAT JSON) " + query),
                                  {"org": org, "order": order_id}).scalar_one()[0]
                print(name, json.dumps(plan["Plan"], separators=(",", ":")))
    finally:
        engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("prepare", "verify"))
    parser.add_argument("port", type=int)
    parser.add_argument("state", type=Path)
    args = parser.parse_args()
    run(args.mode, args.port, args.state)
