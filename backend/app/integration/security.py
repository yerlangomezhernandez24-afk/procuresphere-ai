"""Scoped DPAPI proof keys, signed raw bytes and fixed loopback-only HTTP."""
import base64
import binascii
import hashlib
import hmac
import os
import re
import time
from dataclasses import dataclass
from http.client import HTTPConnection
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException, Request

from .contracts import MAX_BODY

WINDOW = 300
HEADERS = ("X-PS-Organization", "X-PS-Connector", "X-PS-Key-Version", "X-PS-Message", "X-PS-Time", "X-PS-Signature")
PATHS = {"event": "/v1/events", "probe": "/v1/probe", "send_receipt": "/v1/send-receipt"}
RESERVED_PORTS = {5277, 8107, 55437, 11434}
RECEIVE_PORT_RANGE = range(18100, 19000)


class InvalidSignature(ValueError):
    pass


@dataclass(frozen=True)
class Identity:
    org: UUID
    connector: UUID
    version: int
    message: UUID


def vault() -> bytes:
    import win32crypt

    configured = os.environ.get("PROCURE_INTEGRATION_VAULT")
    if not configured:
        raise ValueError("Configurá la bóveda local de integración.")
    with Path(configured).open("rb") as file:
        encrypted = file.read(8193)
    if not encrypted or len(encrypted) > 8192:
        raise ValueError("La bóveda de integración es inválida.")
    try:
        _, secret = win32crypt.CryptUnprotectData(encrypted, None, None, None, 1)
    except Exception as exc:
        raise ValueError("La cuenta de Windows no puede abrir la bóveda.") from exc
    if len(secret) != 32:
        raise ValueError("La bóveda de integración es inválida.")
    return secret


def create_vault(path: Path) -> None:
    import win32crypt

    encrypted = win32crypt.CryptProtectData(os.urandom(32), "ProcureSphere integración local", None, None, None, 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(encrypted)


def checksum(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def scoped_key(root: bytes, identity: Identity, context: str) -> bytes:
    value = f"procuresphere-v1:{context}:{identity.org}:{identity.connector}:{identity.version}".encode("ascii")
    return hmac.digest(root, value, "sha256")


def signed(root: bytes, identity: Identity, context: str, raw: bytes, stamp: int | None = None) -> dict[str, str]:
    when = str(int(time.time()) if stamp is None else stamp)
    text = f"v1\n{context}\n{identity.message}\n{when}\n".encode("ascii")
    proof = base64.b64encode(hmac.digest(scoped_key(root, identity, context), text + raw, "sha256")).decode("ascii")
    values = (str(identity.org), str(identity.connector), str(identity.version), str(identity.message), when, proof)
    return {**dict(zip(HEADERS, values, strict=True)), "Content-Type": "application/json"}


def verify(root: bytes, headers, context: str, raw: bytes) -> Identity:
    try:
        org, connector, version, message, when, proof = (headers[name] for name in HEADERS)
        if not re.fullmatch(r"[1-9][0-9]{0,8}", version) or not re.fullmatch(r"[1-9][0-9]{0,11}", when):
            raise ValueError("invalid format")
        epoch = int(when)
        if abs(int(time.time()) - epoch) > WINDOW:
            raise ValueError("expired")
        result = Identity(UUID(org), UUID(connector), int(version), UUID(message))
        expected = signed(root, result, context, raw, epoch)[HEADERS[-1]]
        if not hmac.compare_digest(base64.b64decode(expected), base64.b64decode(proof, validate=True)):
            raise ValueError("bad signature")
        return result
    except (KeyError, TypeError, ValueError, binascii.Error) as exc:
        raise InvalidSignature("Firma o vigencia inválida.") from exc


def local_port(variable: str) -> int:
    port = int(os.environ.get(variable, "0"))
    if port not in RECEIVE_PORT_RANGE or port in RESERVED_PORTS:
        raise ValueError("El puerto debe pertenecer al rango local reservado para la candidata.")
    return port


def exchange(variable: str, context: str, headers, body: bytes):
    if context == "receipt":
        path = "/api/v1/integration/webhooks/receipts"
    else:
        path = PATHS[context]
    connection = HTTPConnection("127.0.0.1", local_port(variable), timeout=2.0)
    try:
        connection.request("POST", path, body=body, headers=headers)
        response = connection.getresponse()
        raw = response.read(MAX_BODY + 1)
        if len(raw) > MAX_BODY:
            raise ValueError("La respuesta supera el límite.")
        return response.status, raw, response.headers
    finally:
        connection.close()


def post(variable: str, context: str, headers, body: bytes) -> tuple[int, bytes]:
    status, raw, _ = exchange(variable, context, headers, body)
    return status, raw


async def read_limited(request: Request) -> bytes:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(415, "La integración requiere application/json.")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_BODY:
            raise HTTPException(413, "El mensaje supera 64 KiB.")
        raw.extend(chunk)
    return bytes(raw)


def validate_shape(raw: bytes) -> None:
    depth = 0
    escaped = quoted = False
    for byte in raw:
        if escaped:
            escaped = False
        elif quoted and byte == 92:
            escaped = True
        elif byte == 34:
            quoted = not quoted
        elif not quoted and byte in (91, 123):
            depth += 1
            if depth > 12:
                raise ValueError("La carga excede el límite de anidamiento.")
        elif not quoted and byte in (93, 125):
            depth -= 1
