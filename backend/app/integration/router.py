"""Tenant-scoped Integration Hub operations and authenticated ingress."""
import json
from collections import Counter
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import ValidationError

from ..enterprise.auth import DB, Principal
from ..enterprise.core import audit, checked_version, fail, one, rows, run
from ..sourcing.common import packed, public
from ..sourcing.orders import RECEIVABLE, find_order, lines_for
from ..sourcing.receiving import ReceiptInput, receive
from .contracts import (
    ConnectorCommand,
    ConnectorInput,
    Mapping,
    MappingCommand,
    ReceiptFile,
    ReceiptMessage,
    Retry,
    Review,
    schema_registry,
)
from .mapping import DEFAULT, EXAMPLE, transform
from .security import (
    HEADERS,
    Identity,
    InvalidSignature,
    checksum,
    local_port,
    post,
    read_limited,
    signed,
    validate_shape,
    vault,
    verify,
)

router = APIRouter(prefix="/integration", tags=["Enterprise Integration Hub"])
Body = Annotated[bytes, Depends(read_limited)]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=100000)]
COLUMNS = """id,name,state,revision,credential_version,revoked,subscribed,allow_receipts,max_attempts,
             mapping_version,created_at,created_by,last_test_at,last_test_result,cooldown_until"""


def get_connector(db, org, identifier, *, lock=False):
    found = one(db, f"SELECT {COLUMNS} FROM integration_connectors WHERE org_id=:org AND id=:id" +
                (" FOR UPDATE" if lock else ""), org=org, id=identifier)
    if not found:
        fail(404, "connector_not_found", "El conector no está disponible.")
    return found


def scoped_post(connector, org, content, context, message_id=None):
    ident = Identity(org, connector["id"], connector["credential_version"], message_id or uuid4())
    headers = signed(vault(), ident, context, content)
    status, raw = post("PROCURE_ERP_PORT", context, headers, content)
    return ident, status, json.loads(raw)


@router.get("/schemas")
def schemas(actor: Principal):
    actor.require("integration.read")
    return {"contracts": schema_registry(), "order_example": EXAMPLE, "default_mapping": DEFAULT.model_dump()}


@router.get("/connectors")
def connectors(db: DB, actor: Principal):
    actor.require("integration.read")
    return public(rows(db, f"SELECT {COLUMNS} FROM integration_connectors WHERE org_id=:org ORDER BY created_at DESC,id LIMIT 100",
                       org=actor.org_id))


@router.post("/connectors", status_code=201)
def add_connector(data: ConnectorInput, db: DB, actor: Principal):
    actor.require("integration.manage")
    entry = one(db, f"""
        INSERT INTO integration_connectors(org_id,id,name,created_by,subscribed,allow_receipts,max_attempts)
        VALUES(:org,:id,:name,:actor,:subscribed,:allow_receipts,:max_attempts)
        ON CONFLICT(org_id,name) DO NOTHING RETURNING {COLUMNS}
    """, **actor.bindings(), id=uuid4(), **data.model_dump())
    if not entry:
        fail(409, "duplicate_connector", "Ya existe un conector con ese nombre.")
    run(db, """INSERT INTO integration_mappings(org_id,connector_id,version,fields,created_by)
               VALUES(:org,:id,1,CAST(:fields AS jsonb),:actor)""",
        **actor.bindings(), id=entry["id"], fields=packed(DEFAULT.model_dump()["fields"]))
    audit(db, actor, "integration.connector.create", "integration_connector", entry["id"], new="DRAFT")
    return public(entry)


@router.get("/connectors/{identifier}")
def connector_detail(identifier: UUID, db: DB, actor: Principal):
    actor.require("integration.read")
    entry = get_connector(db, actor.org_id, identifier)
    args = {"org": actor.org_id, "id": identifier}
    return public({**entry, "type": "ERP_SANDBOX", "direction": "bidirectional" if entry["allow_receipts"] else "outbound",
                   "credential_ref": f"{identifier}:v{entry['credential_version']}",
                   "mappings": rows(db, """SELECT version,fields,created_at FROM integration_mappings
                                           WHERE org_id=:org AND connector_id=:id ORDER BY version DESC LIMIT 100""", **args),
                   "history": rows(db, """SELECT action,new_state,occurred_at,correlation_id,metadata FROM audit_events
                                          WHERE org_id=:org AND resource_id=:id AND resource='integration_connector'
                                          ORDER BY occurred_at DESC LIMIT 100""", **args)})


@router.post("/connectors/{identifier}/command")
def connector_command(identifier: UUID, data: ConnectorCommand, db: DB, actor: Principal):
    actor.require("integration.manage")
    entry = get_connector(db, actor.org_id, identifier, lock=data.action != "test")
    checked_version(entry["revision"], data.revision)
    if entry["state"] == "ARCHIVED":
        fail(409, "connector_archived", "El conector archivado quedó en solo lectura.")
    result, tested, details = entry["last_test_result"], entry["last_test_at"], None
    state, revision, version, revoked = entry["state"], entry["revision"]+1, entry["credential_version"], entry["revoked"]
    if data.action == "test":
        if revoked:
            fail(409, "credential_revoked", "Rotá la credencial antes de probar el conector.")
        try:
            identity, http_status, body = scoped_post(entry, actor.org_id, b"{}", "probe")
            result = "OK" if http_status == 200 and body.get("boundary") == "erp-sandbox" and body.get("nonce") == str(identity.message) else "REJECTED"
            if result == "OK":
                details = {key: body[key] for key in ("deliveries", "orders")}
        except (OSError, ValueError, KeyError, AttributeError):
            result = "UNAVAILABLE"
        tested = datetime.now(UTC)
    elif data.action == "activate":
        if revoked or result != "OK":
            fail(409, "connector_test_required", "Comprobá el conector con una credencial vigente.")
        try:
            vault()
            local_port("PROCURE_ERP_PORT")
        except (OSError, ValueError) as exc:
            fail(409, "integration_config", str(exc))
        state = "ACTIVE"
    elif data.action == "pause":
        if state != "ACTIVE":
            fail(409, "connector_state", "Solo se pueden pausar conectores activos.")
        state = "PAUSED"
    elif data.action == "archive":
        args = {"org": actor.org_id, "id": identifier}
        pending = one(db, """SELECT id FROM integration_outbox WHERE org_id=:org AND connector_id=:id
                           AND state IN ('PENDING','RETRY','LEASED','DEAD') LIMIT 1""", **args)
        if state == "ACTIVE" or pending:
            fail(409, "connector_has_work", "Pausá el conector y revisá las entregas pendientes.")
        state, revoked = "ARCHIVED", True
    elif data.action == "rotate":
        version, revoked, result, tested = version+1, False, None, None
        state = "PAUSED" if state == "ACTIVE" else state
    else:
        revoked, result, tested = True, None, None
        state = "PAUSED" if state == "ACTIVE" else state

    updated = one(db, f"""
       UPDATE integration_connectors SET state=:state,revision=:revision,credential_version=:version,revoked=:revoked,
           last_test_result=:result,last_test_at=:tested,
           cooldown_until=CASE WHEN :state='ACTIVE' AND :action='activate' THEN NULL ELSE cooldown_until END
       WHERE org_id=:org AND id=:id AND revision=:expected RETURNING {COLUMNS}
    """, org=actor.org_id, id=identifier, state=state, revision=revision, version=version, revoked=revoked,
        result=result, tested=tested, expected=data.revision, action=data.action)
    if not updated:
        fail(409, "version_conflict", "El conector cambió durante el intercambio.")
    audit(db, actor, "integration.connector." + data.action, "integration_connector", identifier, entry["state"], state,
          metadata={"credential_version": version, "probe": result, "revision": revision})
    return public({**updated, "sandbox": details})


def preview(data: Mapping, sample):
    try:
        return {"valid": True, "result": transform(sample, data).model_dump(mode="json")}
    except (ValueError, KeyError):
        fail(422, "incompatible_mapping", "El mapa no satisface el contrato ERP v1 o altera un campo protegido.")


@router.post("/mappings/preview")
def preview_mapping(data: Mapping, actor: Principal):
    actor.require("integration.manage")
    return preview(data, EXAMPLE)


@router.post("/connectors/{identifier}/mappings", status_code=201)
def save_mapping(identifier: UUID, data: MappingCommand, db: DB, actor: Principal):
    actor.require("integration.manage")
    entry = get_connector(db, actor.org_id, identifier, lock=True)
    checked_version(entry["revision"], data.revision)
    if entry["state"] == "ARCHIVED":
        fail(409, "connector_archived", "El conector está archivado.")
    result = preview(data, EXAMPLE)
    version = entry["mapping_version"] + 1
    args = {**actor.bindings(), "id": identifier, "version": version}
    run(db, """INSERT INTO integration_mappings(org_id,connector_id,version,fields,created_by)
               VALUES(:org,:id,:version,CAST(:fields AS jsonb),:actor)""", **args, fields=packed(data.model_dump()["fields"]))
    run(db, "UPDATE integration_connectors SET mapping_version=:version,revision=revision+1 WHERE org_id=:org AND id=:id", **args)
    audit(db, actor, "integration.connector.mapping", "integration_connector", identifier, metadata={"version": version})
    return {**result, "version": version, "revision": entry["revision"] + 1}


LIST = """SELECT o.id,o.original_id,o.connector_id,o.event_id,o.state,o.attempt,o.mapping_version,o.created_at,o.available_at,
               o.finished_at,o.result,e.event_type,e.resource_type,e.resource_id,e.correlation_id,e.contract_version
          FROM integration_outbox o JOIN integration_events e ON e.org_id=o.org_id AND e.id=o.event_id"""


def page(items, limit, offset):
    return public({"items": items[:limit], "next_offset": offset+limit if len(items)>limit else None})


@router.get("/outbox")
def outbox(db: DB, actor: Principal, state: str | None = None, connector: UUID | None = None,
           event: str | None = None, resource: UUID | None = None, correlation: UUID | None = None,
           since: datetime | None = None, until: datetime | None = None, limit: Limit = 25, offset: Offset = 0):
    actor.require("integration.read")
    found = rows(db, LIST + """
        WHERE o.org_id=:org AND (CAST(:state AS text) IS NULL OR o.state=:state)
          AND (CAST(:connector AS uuid) IS NULL OR o.connector_id=:connector)
          AND (CAST(:event AS text) IS NULL OR e.event_type=:event)
          AND (CAST(:resource AS uuid) IS NULL OR e.resource_id=:resource)
          AND (CAST(:correlation AS uuid) IS NULL OR e.correlation_id=:correlation)
          AND (CAST(:since AS timestamptz) IS NULL OR o.created_at>=:since)
          AND (CAST(:until AS timestamptz) IS NULL OR o.created_at<:until)
        ORDER BY o.created_at DESC,o.id DESC LIMIT :limit OFFSET :offset
    """, org=actor.org_id, state=state, connector=connector, event=event, resource=resource, correlation=correlation,
        since=since, until=until, limit=limit+1, offset=offset)
    return page(found, limit, offset)


@router.get("/outbox/{identifier}")
def outbox_detail(identifier: UUID, db: DB, actor: Principal):
    actor.require("integration.read")
    args = {"org": actor.org_id, "id": identifier}
    entry = one(db, LIST + " WHERE o.org_id=:org AND o.id=:id", **args)
    if not entry:
        fail(404, "delivery_not_found", "La entrega no está disponible.")
    evidence = dict(one(db, """SELECT e.payload,e.source,e.source_id,e.occurred_at,e.causation_id,o.prepared
        FROM integration_events e JOIN integration_outbox o ON o.org_id=e.org_id AND o.event_id=e.id
        WHERE o.org_id=:org AND o.id=:id""", **args))
    prepared = evidence.pop("prepared")
    return public({**entry, **evidence, "body_sha256": checksum(prepared) if prepared else None,
                   "attempts": rows(db, """SELECT number,started_at,ended_at,outcome,http_status,duration_ms
                           FROM integration_attempts WHERE org_id=:org AND outbox_id=:id ORDER BY number""", **args)})


@router.post("/outbox/{identifier}/review")
def retry_delivery(identifier: UUID, data: Retry, db: DB, actor: Principal):
    actor.require("integration.manage")
    args = {"org": actor.org_id, "id": identifier}
    row = one(db, "SELECT state,attempt,result FROM integration_outbox WHERE org_id=:org AND id=:id FOR UPDATE", **args)
    if not row:
        fail(404, "delivery_not_found", "La entrega no está disponible.")
    if row["state"] != "DEAD":
        fail(409, "delivery_state", "La entrega no está en la cola de revisión.")
    if data.action == "retry" and (row["result"] or {}).get("classification") not in {
        "TIMEOUT", "TRANSPORT_UNAVAILABLE", "REMOTE_TEMPORARY", "RETRY_EXHAUSTED", "CREDENTIAL_UNAVAILABLE", "REMOTE_AUTHENTICATION", "CONNECTOR_POLICY_CHANGED",
    }:
        fail(409, "delivery_retry_unsafe", "El rechazo requiere revisión del contrato y un mensaje nuevo.")
    state = "RETRY" if data.action == "retry" else "ACKNOWLEDGED"
    run(db, """UPDATE integration_outbox SET state=:state,
        round_start=CASE WHEN :state='RETRY' THEN attempt ELSE round_start END,available_at=clock_timestamp(),
        finished_at=CASE WHEN :state='RETRY' THEN NULL ELSE finished_at END WHERE org_id=:org AND id=:id""", **args, state=state)
    audit(db, actor, "integration.delivery." + data.action, "integration_delivery", identifier, "DEAD", state,
          metadata={"reason": data.reason})
    return {"id": identifier, "state": state}


def receipt_data(message, version):
    return ReceiptInput.model_validate({"version": version, "delivery_reference": message.reference, "lines": [
        {"position": line.position, "delivered": line.delivered, "accepted": line.accepted,
         "rejected": line.rejected, "notes": line.reason} for line in message.lines]})


def accept_receipt(db, connector, org, message, digest, source):
    args = {"org": org, "connector": connector, "external": message.id}
    found = one(db, """SELECT id,state,content_sha256 FROM integration_inbox
                       WHERE org_id=:org AND connector_id=:connector AND external_id=:external""", **args)
    if not found:
        order = find_order(db, org, message.order_id)
        confirmed = one(db, """SELECT o.id FROM integration_outbox o JOIN integration_events e ON
                         e.org_id=o.org_id AND e.id=o.event_id
                         WHERE o.org_id=:org AND o.connector_id=:connector AND e.resource_id=:order
                           AND e.event_type='purchase.order.issued' AND e.correlation_id=:correlation AND o.state='DELIVERED'""",
                        **args, order=message.order_id, correlation=message.correlation_id)
        if not confirmed:
            fail(409, "receipt_link_unconfirmed", "La orden y correlación requieren una entrega confirmada a este conector.")
        if order["state"] not in RECEIVABLE:
            fail(409, "order_not_receivable", "La orden no admite recepciones.")
        pending = {row["position"]: row for row in lines_for(db, order)}
        for line in receipt_data(message, order["version"]).lines:
            official = pending.get(line.position)
            if not official or line.delivered > official["pending"] or (
                official["unit"] == "EACH" and any(number != number.to_integral_value() for number in (line.accepted, line.rejected))
            ):
                fail(422, "receipt_lines", "La posición o cantidad externa no coincide con la orden.")
        found = one(db, """INSERT INTO integration_inbox(org_id,connector_id,external_id,order_id,correlation_id,
                             contract_version,content_sha256,payload,source)
                           VALUES(:org,:connector,:external,:order,:correlation,:version,:digest,CAST(:payload AS jsonb),:source)
                           ON CONFLICT(org_id,connector_id,external_id) DO NOTHING RETURNING id,state,content_sha256""",
                    **args, order=message.order_id, correlation=message.correlation_id, version=message.contract_version,
                    digest=digest, payload=message.model_dump_json(), source=source)
        if not found:
            found = one(db, """SELECT id,state,content_sha256 FROM integration_inbox
                               WHERE org_id=:org AND connector_id=:connector AND external_id=:external""", **args)
    if found["content_sha256"] != digest:
        fail(409, "receipt_idempotency_conflict", "El identificador externo corresponde a otro contenido.")
    return public(found)


@router.post("/webhooks/receipts", status_code=202, openapi_extra={"requestBody": {"required": True, "content": {
    "application/json": {"schema": {"type": "object", "description": "erp.receipt v1. Esquema en GET /integration/schemas."}}}},
    "parameters": [{"name": name, "in": "header", "required": True, "schema": {"type": "string"}} for name in HEADERS]})
def webhook(request: Request, raw: Body, db: DB):
    try:
        identity = verify(vault(), request.headers, "receipt", raw)
    except InvalidSignature:
        fail(401, "invalid_webhook_signature", "Firma o vigencia inválida.")
    except (OSError, ValueError):
        fail(503, "integration_unavailable", "La bóveda de integración no está disponible.")
    connector = get_connector(db, identity.org, identity.connector, lock=True)
    if connector["state"] != "ACTIVE" or connector["revoked"] or not connector["allow_receipts"] or (
        connector["credential_version"] != identity.version
    ):
        fail(403, "integration_scope", "La credencial o el conector no autoriza recepciones.")
    try:
        validate_shape(raw)
        message = ReceiptMessage.model_validate_json(raw)
    except (ValidationError, ValueError):
        fail(422, "unsupported_inbound_contract", "La carga no satisface el contrato de recepción v1.")
    if identity.message != message.id:
        fail(403, "integration_scope", "El mensaje firmado no coincide con la carga.")
    return accept_receipt(db, identity.connector, identity.org, message, checksum(raw), "WEBHOOK")


@router.get("/inbox")
def inbox(db: DB, actor: Principal, limit: Limit = 25, offset: Offset = 0):
    if not actor.has("integration.receipt"):
        actor.require("integration.read")
    found = rows(db, """SELECT id,connector_id,external_id,order_id,correlation_id,contract_version,source,received_at,state,
                               result,content_sha256
                        FROM integration_inbox WHERE org_id=:org ORDER BY received_at DESC,id DESC LIMIT :limit OFFSET :offset""",
                 org=actor.org_id, limit=limit+1, offset=offset)
    return page(found, limit, offset)


def inbox_message(db, org, identifier, lock=False):
    entry = one(db, "SELECT * FROM integration_inbox WHERE org_id=:org AND id=:id" + (" FOR UPDATE" if lock else ""),
                org=org, id=identifier)
    if not entry:
        fail(404, "inbox_not_found", "El mensaje no está disponible.")
    return entry


@router.get("/inbox/{identifier}")
def inbox_detail(identifier: UUID, db: DB, actor: Principal):
    if not actor.has("integration.receipt"):
        actor.require("integration.read")
    return public(inbox_message(db, actor.org_id, identifier))


@router.post("/inbox/{identifier}/review")
def review_receipt(identifier: UUID, data: Review, db: DB, actor: Principal):
    actor.require("integration.receipt")
    actor.require("receipt.write")
    entry = inbox_message(db, actor.org_id, identifier, lock=True)
    if entry["state"] != "IN_REVIEW":
        fail(409, "inbox_state", "El mensaje ya fue revisado.")
    scoped_actor = type(actor)(actor.user_id, actor.org_id, actor.roles, actor.department_id, entry["correlation_id"])
    if data.action == "apply":
        message = ReceiptMessage.model_validate(entry["payload"])
        order = find_order(db, actor.org_id, message.order_id, lock=True)
        recorded = receive(message.order_id, receipt_data(message, order["version"]), db, scoped_actor, "hub-receipt-" + str(identifier))
        result = {"receipt_id": str(recorded.receipt_id), "order_state": recorded.state, "reason": data.reason}
        state = "APPLIED"
    else:
        result = {"reason": data.reason}
        state = "REJECTED"
    run(db, """UPDATE integration_inbox SET state=:state,result=CAST(:result AS jsonb),reviewed_by=:actor,
                      reviewed_at=clock_timestamp() WHERE org_id=:org AND id=:id""",
        **actor.bindings(), id=identifier, state=state, result=packed(result))
    audit(db, scoped_actor, "integration.inbox." + data.action, "integration_receipt", identifier, "IN_REVIEW", state,
          metadata={"order_id": entry["order_id"], "external_id": entry["external_id"]})
    return {"id": identifier, "state": state, "result": result}


@router.get("/trace/{correlation}")
def trace(correlation: UUID, db: DB, actor: Principal):
    actor.require("integration.read")
    args = {"org": actor.org_id, "trace": correlation}
    ancestry = rows(db, """SELECT DISTINCT p.id,p.req_id,p.rfq_id,p.award_id FROM purchase_orders p
                        JOIN integration_events e ON e.org_id=p.org_id AND e.resource_id=p.id
                        WHERE p.org_id=:org AND e.correlation_id=:trace AND e.resource_type='purchase_order' LIMIT 20""", **args)
    resources = sorted({value for row in ancestry for value in row.values() if value})
    return public({
        "events": rows(db, """SELECT id,event_type,resource_type,resource_id,occurred_at,source,source_id,causation_id,
                              contract_version,correlation_id FROM integration_events
                              WHERE org_id=:org AND (correlation_id=:trace OR resource_id=ANY(CAST(:resources AS uuid[])))
                              ORDER BY occurred_at,id LIMIT 100""", **args, resources=resources),
        "deliveries": rows(db, LIST + " WHERE e.org_id=:org AND e.correlation_id=:trace ORDER BY o.created_at,o.id LIMIT 100", **args),
        "attempts": rows(db, """SELECT a.outbox_id,a.number,a.outcome,a.http_status,a.duration_ms,a.started_at,a.ended_at
                     FROM integration_attempts a JOIN integration_outbox o ON o.org_id=a.org_id AND o.id=a.outbox_id
                     JOIN integration_events e ON e.org_id=o.org_id AND e.id=o.event_id
                     WHERE a.org_id=:org AND e.correlation_id=:trace ORDER BY a.started_at,a.number LIMIT 100""", **args),
        "workflow": rows(db, """SELECT a.execution_id,a.action,a.new_state,a.occurred_at,a.causation_id
                    FROM automation_activity a LEFT JOIN automation_outbox e ON e.org_id=a.org_id AND e.id=a.causation_id
                    WHERE a.org_id=:org AND (a.correlation_id=:trace OR e.correlation_id=:trace)
                    ORDER BY a.occurred_at,a.id LIMIT 100""", **args),
        "inbox": rows(db, """SELECT id,external_id,state,source,order_id,received_at,reviewed_at,result FROM integration_inbox
                             WHERE org_id=:org AND correlation_id=:trace ORDER BY received_at,id LIMIT 100""", **args),
        "audit": rows(db, """SELECT id,action,resource,resource_id,occurred_at,previous_state,new_state
                           FROM audit_events WHERE org_id=:org AND correlation_id=:trace ORDER BY occurred_at,id LIMIT 100""", **args),
    })


@router.get("/metrics")
def metrics(db: DB, actor: Principal):
    actor.require("integration.read")
    args = {"org": actor.org_id}
    queues = rows(db, """SELECT state,count(*) AS count FROM integration_outbox WHERE org_id=:org GROUP BY state""", **args)
    inbox_states = rows(db, """SELECT state,count(*) AS count FROM integration_inbox WHERE org_id=:org GROUP BY state""", **args)
    connectors = rows(db, """SELECT state,count(*) AS count FROM integration_connectors WHERE org_id=:org GROUP BY state""", **args)
    attempts = one(db, """SELECT count(*) AS attempts,count(*) FILTER(WHERE a.number>1) AS retries,
                    round(avg(a.duration_ms) FILTER(WHERE a.outcome='DELIVERED'),1) AS delivery_mean_ms
                    FROM integration_attempts a WHERE a.org_id=:org""", **args)
    outcomes = Counter({row["state"]: row["count"] for row in queues})
    total = outcomes["DELIVERED"]+outcomes["DEAD"]+outcomes["ACKNOWLEDGED"]
    return public({"outbox": outcomes, "inbox": {row["state"]: row["count"] for row in inbox_states},
                   "connectors": {row["state"]: row["count"] for row in connectors},
                   "success": {"numerator": outcomes["DELIVERED"], "denominator": total, "ratio": outcomes["DELIVERED"]/total if total else None},
                   "degraded": one(db, """SELECT count(*) AS n FROM integration_connectors WHERE org_id=:org AND state='ACTIVE'
                                          AND cooldown_until>clock_timestamp()""", **args)["n"],
                   "oldest_dlq": one(db, """SELECT min(finished_at) AS oldest FROM integration_outbox WHERE org_id=:org AND state='DEAD'""", **args)["oldest"],
                   **attempts})


RETENTION = (
    ("eventos empresariales", "integration_events", "occurred_at", 365, "true", "Linaje y entregas vinculadas."),
    ("entregas confirmadas", "integration_outbox", "finished_at", 180, "state='DELIVERED'", "Claves y huellas de deduplicación."),
    ("inbox revisado", "integration_inbox", "reviewed_at", 365, "state IN ('APPLIED','REJECTED')", "Identificador externo y expediente oficial."),
    ("intentos finalizados", "integration_attempts", "ended_at", 180, "true", "Investigación de fallos y reenvíos."),
    ("DLQ reconocida", "integration_outbox", "finished_at", 365, "state='ACKNOWLEDGED'", "Conservar resolución y mensaje original."),
    ("auditoría", "audit_events", "occurred_at", 730, "true", "Proteger evidencia empresarial."),
    ("snapshots", "analytics_snapshots", "created_at", 365, "true", "Proteger dependencias de escenarios e informes."),
    ("exportaciones", "analytics_exports", "created_at", 180, "true", "Manifiesto y archivo reproducible."),
    ("simulaciones", "analytics_scenarios", "created_at", 365, "true", "Supuestos y reproducción."),
    ("evaluaciones IA", "ai_evaluations", "created_at", 365, "true", "Evidencia de gobierno."),
    ("correcciones revisadas", "integration_corrections", "reviewed_at", 365, "state IN ('APPROVED','REJECTED')", "Debe conservarse junto con originales y acuses."),
    ("documentos verificados", "ap_documents", "created_at", 730, "status='VERIFIED'", "Resguardar vínculos, huellas y versiones de documentos."),
    ("idempotencia compras", "procurement_idempotency", "created_at", 365, "true", "Conservar claves frente a reintentos tardíos. Solo inventario."),
    ("idempotencia aprobación", "idempotency_records", "created_at", 365, "true", "Conservar decisiones referenciadas. Solo inventario."),
)


@router.get("/retention")
def retention(db: DB, actor: Principal):
    actor.require("integration.read")
    report = []
    for label, table, timestamp, days, fixed_filter, reason in RETENTION:
        result = one(db, f"""SELECT count(*) AS candidates,min({timestamp}) AS oldest FROM {table}
            WHERE org_id=:org AND ({fixed_filter}) AND {timestamp} < clock_timestamp()-make_interval(days=>:days)""",
                     org=actor.org_id, days=days)
        report.append({"collection": label, "days": days, **result, "guard": reason})
    return public({"dry_run": True, "evaluated_at": datetime.now(UTC), "rows": report,
                   "local_files": {"logs": 30, "temporary": 7, "assessment": "Inventario manual, conservando evidencia referenciada."}})


@router.post("/connectors/{identifier}/sandbox/receipts", status_code=202)
def sandbox_receipt(identifier: UUID, message: ReceiptMessage, db: DB, actor: Principal):
    actor.require("integration.manage")
    connector = get_connector(db, actor.org_id, identifier)
    if connector["state"] != "ACTIVE" or connector["revoked"] or not connector["allow_receipts"]:
        fail(409, "integration_scope", "Activá la recepción del conector.")
    try:
        _, status, body = scoped_post(connector, actor.org_id, message.model_dump_json().encode(), "send_receipt", message.id)
    except (OSError, ValueError):
        fail(503, "sandbox_unavailable", "El sandbox no confirmó la solicitud.")
    if status not in (200, 202):
        fail(status if status in (404,409,422) else 502, "sandbox_rejected", "El sandbox o el Hub rechazaron el intercambio.")
    return body


@router.post("/files/receipts", status_code=202)
def import_receipts(raw: Body, db: DB, actor: Principal, mode: Literal["preview", "submit"] = "preview"):
    actor.require("integration.receipt")
    actor.require("receipt.write")
    try:
        validate_shape(raw)
        bulk = ReceiptFile.model_validate_json(raw)
    except (ValidationError, ValueError):
        fail(422, "integration_file_invalid", "El archivo JSON debe contener hasta 20 recepciones v1 válidas.")
    connector = get_connector(db, actor.org_id, bulk.connector_id, lock=True)
    if connector["state"] != "ACTIVE" or not connector["allow_receipts"] or connector["revoked"]:
        fail(409, "integration_scope", "El conector no admite propuestas de recepción.")
    results = []
    for index, message in enumerate(bulk.rows, 1):
        try:
            with db.begin_nested() as savepoint:
                result = accept_receipt(db, bulk.connector_id, actor.org_id, message, checksum(message.model_dump_json().encode()), "FILE_JSON")
                if mode == "preview":
                    savepoint.rollback()
            results.append({"row": index, "status": "VALID" if mode == "preview" else result["state"],
                            **({"id": result["id"]} if mode == "submit" else {})})
        except HTTPException as error:
            results.append({"row": index, "status": "REJECTED", "code": error.detail.get("code", "validation")})
    if mode == "submit":
        audit(db, actor, "integration.file.submit", "integration_connector", connector["id"],
              metadata={"sha256": checksum(raw), "rows": len(results)})
    return {"sha256": checksum(raw), "mode": mode, "rows": results}


@router.get("/outbox/{identifier}/file")
def export_delivery(identifier: UUID, db: DB, actor: Principal):
    value = outbox_detail(identifier, db, actor)
    raw = packed(value).encode()
    return Response(raw, media_type="application/json", headers={
        "Content-Disposition": f'attachment; filename="integration-{identifier}.json"',
        "X-Content-SHA256": checksum(raw), "X-Content-Type-Options": "nosniff",
    })
