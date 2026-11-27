"""Standalone ERP sandbox with its own SQLite persistence and HTTP boundary."""
import json
import os
import sqlite3
from contextlib import asynccontextmanager, closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import Response
from pydantic import ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .contracts import Ack, EventMessage, ReceiptMessage
from .security import (
    Identity,
    InvalidSignature,
    checksum,
    post,
    read_limited,
    signed,
    validate_shape,
    vault,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS deliveries (
    org TEXT NOT NULL, connector TEXT NOT NULL, id TEXT NOT NULL, digest TEXT NOT NULL,
    event_type TEXT NOT NULL, correlation_id TEXT NOT NULL, recorded_at TEXT NOT NULL,
    PRIMARY KEY(org,connector,id)
);
CREATE TABLE IF NOT EXISTS orders (
    org TEXT NOT NULL, order_id TEXT NOT NULL, correlation_id TEXT NOT NULL,
    body TEXT NOT NULL, recorded_at TEXT NOT NULL, PRIMARY KEY(org,order_id)
);
"""


def db_path():
    return Path(os.environ["PROCURE_ERP_DB"])


def connect():
    return sqlite3.connect(db_path(), timeout=3.0)


@asynccontextmanager
async def lifespan(_app):
    with closing(connect()) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
    yield


app = FastAPI(title="ERP sandbox genérico", version="1.0.0", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])


@app.get("/health")
def health():
    with closing(connect()) as db:
        db.execute("SELECT 1 FROM deliveries LIMIT 1")
    return {"status": "ok", "boundary": "erp-sandbox"}


Body = Annotated[bytes, Depends(read_limited)]


def authenticated(request, raw, context):
    try:
        return verify_request(request, raw, context)
    except InvalidSignature as exc:
        raise HTTPException(401, "Firma o vigencia inválida.") from exc
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "Credencial de sandbox no disponible.") from exc


def verify_request(request, raw, context):
    from .security import verify

    return verify(vault(), request.headers, context, raw)


@app.post("/v1/probe")
def probe(request: Request, body: Body):
    identity = authenticated(request, body, "probe")
    if body != b"{}":
        raise HTTPException(422, "Contrato de comprobación inválido.")
    with closing(connect()) as db:
        count = db.execute("SELECT count(*) FROM orders WHERE org=?", (str(identity.org),)).fetchone()[0]
        deliveries = db.execute("SELECT count(*) FROM deliveries WHERE org=? AND connector=?",
                                (str(identity.org), str(identity.connector))).fetchone()[0]
    return {"boundary": "erp-sandbox", "status": "OK", "nonce": str(identity.message),
            "orders": count, "deliveries": deliveries}


def signed_result(identity, status, data):
    payload = json.dumps(data, separators=(",", ":")).encode()
    return Response(payload, status_code=status, headers=signed(vault(), identity, f"event-response-{status}", payload))


@app.post("/v1/events", response_model=Ack)
def accept(request: Request, body: Body):
    identity = authenticated(request, body, "event")
    try:
        validate_shape(body)
        event = EventMessage.model_validate_json(body)
    except (ValidationError, ValueError):
        return signed_result(identity, 422, {"id": str(identity.message), "organization": str(identity.org),
                              "content_sha256": checksum(body), "status": "REJECTED_BEFORE_EFFECT"})
    if (event.organization, event.connector, event.id) != (identity.org, identity.connector, identity.message):
        raise HTTPException(403, "Alcance de evento incompatible.")
    tenant, connector, identifier = str(identity.org), str(identity.connector), str(identity.message)
    digest = checksum(body)
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT digest,recorded_at FROM deliveries WHERE org=? AND connector=? AND id=?",
                              (tenant, connector, identifier)).fetchone()
        if existing and existing[0] != digest:
            raise HTTPException(409, "La entrega ya existe con otro contenido.")
        recorded = existing[1] if existing else datetime.now(UTC).isoformat()
        if not existing:
            db.execute("INSERT INTO deliveries VALUES (?,?,?,?,?,?,?)",
                       (tenant, connector, identifier, digest, event.event_type, str(event.correlation_id), recorded))
            if event.event_type == "purchase.order.issued":
                order = event.payload.model_dump_json()
                previous = db.execute("SELECT body FROM orders WHERE org=? AND order_id=?",
                                      (tenant, str(event.resource_id))).fetchone()
                if previous and json.loads(previous[0]) != json.loads(order):
                    raise HTTPException(409, "La orden ya existe con otro contenido.")
                db.execute("INSERT OR IGNORE INTO orders VALUES (?,?,?,?,?)",
                           (tenant, str(event.resource_id), str(event.correlation_id), order, recorded))
            if os.getenv("PROCURE_ERP_FAULT") == "before_commit":
                os._exit(73)
    if not existing and os.getenv("PROCURE_ERP_FAULT") == "after_commit":
        os._exit(74)
    ack = Ack(id=identity.message, organization=identity.org, content_sha256=digest,
              status="ACCEPTED", recorded_at=datetime.fromisoformat(recorded))
    return signed_result(identity, 200, ack.model_dump(mode="json"))


@app.post("/v1/send-receipt")
def send_receipt(request: Request, body: Body):
    scope = authenticated(request, body, "send_receipt")
    try:
        validate_shape(body)
        receipt = ReceiptMessage.model_validate_json(body)
    except (ValidationError, ValueError) as exc:
        raise HTTPException(422, "La recepción no satisface el contrato ERP v1.") from exc
    if receipt.id != scope.message:
        raise HTTPException(403, "Identificador de entrega incompatible.")
    with closing(connect()) as db:
        found = db.execute("SELECT correlation_id FROM orders WHERE org=? AND order_id=?",
                           (str(scope.org), str(receipt.order_id))).fetchone()
    if not found or found[0] != str(receipt.correlation_id):
        raise HTTPException(404, "La orden o correlación no consta en el sandbox.")
    headers = signed(vault(), Identity(scope.org, scope.connector, scope.version, receipt.id), "receipt", body)
    try:
        status, response = post("PROCURE_HUB_PORT", "receipt", headers, body)
        if status not in (200, 202, 409, 422):
            raise HTTPException(502, "El Hub no confirmó el transporte.")
        return Response(response, status_code=status, media_type="application/json")
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "El Hub de integración no está disponible.") from exc
