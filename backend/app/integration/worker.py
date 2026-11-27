"""Durable, bounded at-least-once delivery worker."""
import json
import logging
import os
import random
from datetime import UTC, datetime, timedelta
from http.client import HTTPException
from time import perf_counter, sleep
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError

from ..enterprise.core import one, run
from ..enterprise.db import Enterprise, database_url
from ..sourcing.common import packed
from .contracts import MAX_BODY, ORDER, Ack, EventMessage, Mapping
from .mapping import transform
from .security import Identity, InvalidSignature, checksum, exchange, signed, vault, verify

LOG = logging.getLogger("procuresphere.integration")
LEASE_SECONDS = 8


def message(row):
    payload = row["payload"]
    if row["event_type"] == ORDER:
        payload = transform(payload, Mapping.model_validate({"fields": row["fields"]})).model_dump(mode="json")
    contract = EventMessage.model_validate({
        "id": row["id"], "event_id": row["event_id"], "event_type": row["event_type"],
        "contract_version": row["contract_version"], "organization": row["org_id"], "connector": row["connector_id"],
        "resource_id": row["resource_id"], "resource_type": row["resource_type"], "occurred_at": row["occurred_at"],
        "correlation_id": row["correlation_id"], "causation_id": row["causation_id"], "source": row["source"],
        "source_id": row["source_id"], "mapping_version": row["mapping_version"], "payload": payload,
    })
    body = packed(contract.model_dump(mode="json")).encode()
    if len(body) > MAX_BODY:
        raise ValueError("La carga supera su límite.")
    return body


def claim(service):
    with service.sessions.begin() as db:
        row = one(db, """
            SELECT o.*,e.event_type,e.contract_version,e.resource_id,e.resource_type,e.occurred_at,e.correlation_id,
                   e.causation_id,e.source,e.source_id,e.payload,m.fields,c.credential_version
            FROM integration_outbox o JOIN integration_connectors c ON c.org_id=o.org_id AND c.id=o.connector_id
            JOIN integration_events e ON e.org_id=o.org_id AND e.id=o.event_id
            JOIN integration_mappings m ON m.org_id=o.org_id AND m.connector_id=o.connector_id AND m.version=o.mapping_version
            WHERE c.state='ACTIVE' AND NOT c.revoked AND (c.cooldown_until IS NULL OR c.cooldown_until<=clock_timestamp())
             AND ((o.state IN ('PENDING','RETRY') AND o.available_at<=clock_timestamp())
               OR (o.state='LEASED' AND o.lease_until<=clock_timestamp()))
            ORDER BY o.available_at,o.id LIMIT 1 FOR UPDATE OF o SKIP LOCKED
        """)
        if not row:
            return None
        args = {"org": row["org_id"], "id": row["id"]}
        if row["state"] == "LEASED":
            run(db, """UPDATE integration_attempts SET outcome='LEASE_EXPIRED',ended_at=clock_timestamp()
                       WHERE org_id=:org AND outbox_id=:id AND number=:number AND outcome='STARTED'""",
                **args, number=row["attempt"])
        if row["attempt"] - row["round_start"] >= row["max_attempts"]:
            run(db, """UPDATE integration_outbox SET state='DEAD',finished_at=clock_timestamp(),
                       lease_token=NULL,lease_until=NULL,result='{"classification":"RETRY_EXHAUSTED"}'
                       WHERE org_id=:org AND id=:id""", **args)
            return None

        try:
            raw = bytes(row["prepared"]) if row["prepared"] is not None else message(row)
        except (ValueError, KeyError):
            finish_mapping(db, args, row["attempt"] + 1)
            return None

        token, number = uuid4(), row["attempt"] + 1
        run(db, """UPDATE integration_outbox SET state='LEASED',lease_token=:token,attempt=:number,
                   lease_until=clock_timestamp()+make_interval(secs=>:lease),prepared=:body
                   WHERE org_id=:org AND id=:id""", **args, token=token, number=number, lease=LEASE_SECONDS, body=raw)
        run(db, "INSERT INTO integration_attempts(org_id,outbox_id,number) VALUES(:org,:id,:number)", **args, number=number)
        return {**row, "lease_token": token, "attempt": number, "body": raw}


def finish_mapping(db, args, number):
    run(db, """UPDATE integration_outbox SET state='DEAD',attempt=:number,finished_at=clock_timestamp(),
               lease_token=NULL,lease_until=NULL,result='{"classification":"MAPPING_INVALID"}'
               WHERE org_id=:org AND id=:id""", **args, number=number)
    run(db, """INSERT INTO integration_attempts(org_id,outbox_id,number,ended_at,outcome)
               VALUES(:org,:id,:number,clock_timestamp(),'MAPPING_INVALID')""", **args, number=number)


def send(row):
    identity = Identity(row["org_id"], row["connector_id"], row["credential_version"], row["id"])
    raw = row["body"]
    try:
        headers = signed(vault(), identity, "event", raw)
    except (OSError, ValueError):
        return "CREDENTIAL_UNAVAILABLE", None, None
    try:
        status, body, response_headers = exchange("PROCURE_ERP_PORT", "event", headers, raw)
    except TimeoutError:
        return "TIMEOUT", None, None
    except (OSError, HTTPException):
        return "TRANSPORT_UNAVAILABLE", None, None
    except ValueError:
        return "INVALID_DESTINATION_OR_RESPONSE", None, None
    if 200 <= status < 300 or status == 422:
        try:
            if verify(vault(), response_headers, f"event-response-{status}", body) != identity:
                raise InvalidSignature("Alcance de respuesta incompatible.")
        except (InvalidSignature, ValueError, OSError):
            return "INVALID_ACK", status, None
    if 200 <= status < 300:
        try:
            ack = Ack.model_validate_json(body)
        except ValidationError:
            return "INVALID_ACK", status, None
        if (ack.organization, ack.id, ack.content_sha256) != (identity.org, identity.message, checksum(raw)):
            return "INVALID_ACK", status, None
        return "DELIVERED", status, ack.model_dump(mode="json")
    if status == 422:
        try:
            proof = json.loads(body)
        except ValueError:
            return "INVALID_ACK", status, None
        if proof != {"id": str(identity.message), "organization": str(identity.org),
                      "content_sha256": checksum(raw), "status": "REJECTED_BEFORE_EFFECT"}:
            return "INVALID_ACK", status, None
        return "REMOTE_CONTRACT", status, proof
    if status in {408, 425, 429} or status >= 500:
        return "REMOTE_TEMPORARY", status, None
    return {401: "REMOTE_AUTHENTICATION", 403: "REMOTE_AUTHORIZATION", 409: "REMOTE_CONFLICT",
            422: "REMOTE_CONTRACT"}.get(status, "REMOTE_REJECTED"), status, None


def complete(service, row, classification, status, ack, time_ms):
    temporary = classification in {"TIMEOUT", "TRANSPORT_UNAVAILABLE", "REMOTE_TEMPORARY", "CONNECTOR_POLICY_CHANGED"}
    count = row["attempt"] - row["round_start"]
    retry = temporary and count < row["max_attempts"]
    delivered = classification == "DELIVERED"
    state = "DELIVERED" if delivered else "RETRY" if retry else "DEAD"
    pause = min(60, 2 ** count) + random.uniform(0, 0.75) if retry else 0
    result = {"classification": classification, "status": status, "ack": ack if delivered else None}
    if classification == "REMOTE_CONTRACT" and ack:
        result["pre_effect_rejection"] = ack
    args = {"org": row["org_id"], "id": row["id"], "token": row["lease_token"], "number": row["attempt"]}
    with service.sessions.begin() as db:
        changed = run(db, """
            UPDATE integration_outbox SET state=:state,lease_token=NULL,lease_until=NULL,result=CAST(:result AS jsonb),
                 available_at=clock_timestamp()+make_interval(secs=>:delay),
                 finished_at=CASE WHEN :state='RETRY' THEN NULL ELSE clock_timestamp() END
            WHERE org_id=:org AND id=:id AND state='LEASED' AND lease_token=:token AND lease_until>clock_timestamp()
        """, **args, state=state, result=packed(result), delay=pause).rowcount
        if not changed:
            return False
        run(db, """UPDATE integration_attempts SET outcome=:outcome,ended_at=clock_timestamp(),
                   http_status=:status,duration_ms=:duration WHERE org_id=:org AND outbox_id=:id AND number=:number""",
            **args, outcome=classification, status=status, duration=time_ms)
        if temporary and count >= 2:
            run(db, """UPDATE integration_connectors
                       SET cooldown_until=greatest(cooldown_until,:until)
                       WHERE org_id=:org AND id=:connector""",
                org=row["org_id"], connector=row["connector_id"], until=datetime.now(UTC) + timedelta(seconds=5))
    LOG.info(packed({"event": "integration_attempt", "id": row["id"], "connector_id": row["connector_id"],
                     "event_id": row["event_id"], "correlation_id": row["correlation_id"], "attempt": row["attempt"],
                     "duration_ms": time_ms, "state": state, "classification": classification, "status": status}))
    return True


def tick(service):
    row = claim(service)
    if not row:
        return False
    fault = os.getenv("PROCURE_INTEGRATION_WORKER_FAULT")
    if fault == "after_claim":
        os._exit(75)
    began = perf_counter()
    with service.sessions.begin() as db:
        effective = one(db, """SELECT id FROM integration_connectors WHERE org_id=:org AND id=:id
                      AND state='ACTIVE' AND NOT revoked AND credential_version=:version""",
                        org=row["org_id"], id=row["connector_id"], version=row["credential_version"])
    code, status, ack = send(row) if effective else ("CONNECTOR_POLICY_CHANGED", None, None)
    if code == "DELIVERED" and fault == "after_ack":
        os._exit(76)
    complete(service, row, code, status, ack, round((perf_counter() - began)*1000))
    return True


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    service = Enterprise(database_url())
    if not service.engine.url.database.startswith(("procuresphere_test_", "procuresphere_e2e_", "procuresphere_phase61_")):
        raise RuntimeError("El worker requiere una base candidata aislada.")
    service.check()
    try:
        while True:
            try:
                if not tick(service):
                    sleep(0.3)
            except DBAPIError:
                LOG.warning(json.dumps({"event": "integration_storage_unavailable"}))
                sleep(1)
    finally:
        service.engine.dispose()


if __name__ == "__main__":
    main()
