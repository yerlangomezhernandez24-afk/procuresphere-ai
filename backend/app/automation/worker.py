import argparse
import json
import logging
import os
from time import monotonic, sleep
from uuid import uuid4

from sqlalchemy.exc import DBAPIError

from ..enterprise.core import run
from ..enterprise.db import Enterprise, database_url
from ..intelligence.worker import Runner
from .runtime import apply_node, claim, classify, dispatch, reject_attempt

LOGGER = logging.getLogger("procuresphere.worker")


def pulse(service, identity):
    with service.sessions.begin() as db:
        run(db, """INSERT INTO automation_workers(worker,heartbeat_at) VALUES (:worker,clock_timestamp())
           ON CONFLICT(worker) DO UPDATE SET heartbeat_at=excluded.heartbeat_at""", worker=identity)
        run(db, "DELETE FROM automation_workers WHERE heartbeat_at<clock_timestamp()-interval '1 day'")


def work_once(service, identity):
    with service.sessions.begin() as db:
        dispatched = dispatch(db)
    with service.sessions.begin() as db:
        ticket = claim(db, identity)
    if ticket:
        ticket_data = [str(value) for value in ticket]
        try:
            with service.sessions.begin() as db:
                saved_effect = apply_node(db, ticket, identity)
            if saved_effect:
                with service.sessions.begin() as db:
                    apply_node(db, ticket, identity)
        except Exception as exc:
            code, transient = classify(exc)
            with service.sessions.begin() as db:
                reject_attempt(db, ticket, identity, code, transient)
            LOGGER.warning(json.dumps({"event": "workflow_attempt_failed", "org": ticket_data[0],
                                      "execution": ticket_data[1], "attempt": ticket_data[2], "code": code}))
    return dispatched or ticket is not None


def main():
    parser = argparse.ArgumentParser(description="Worker PostgreSQL de ProcureSphere")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    if os.environ.get("PROCURE_AUTOMATION") != "1":
        parser.error("El runtime requiere habilitación local explícita.")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    service = Enterprise(database_url())
    service.check()
    identity = f"local-worker-{uuid4().hex}"
    LOGGER.info(json.dumps({"event": "workflow_worker_started", "worker": identity}))
    heartbeat = 0.0
    intelligence = Runner(service, identity, os.environ.get("PROCURE_AI") == "1").start()
    try:
        while True:
            try:
                if monotonic() >= heartbeat:
                    pulse(service, identity)
                    heartbeat = monotonic() + 3
                processed = work_once(service, identity)
            except DBAPIError as exc:
                LOGGER.warning(json.dumps({"event": "workflow_worker_storage_unavailable",
                                           "error": type(exc).__name__, "worker": identity}))
                if args.once:
                    raise
                sleep(2)
                continue
            if args.once:
                return
            if not processed:
                sleep(0.35)
    except KeyboardInterrupt:
        pass
    finally:
        intelligence.stop()
        service.engine.dispose()


if __name__ == "__main__":
    main()
