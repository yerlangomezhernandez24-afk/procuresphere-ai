import asyncio
import hashlib
import re
import unicodedata
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response

from ..enterprise.auth import DB, Principal, SupplierPrincipal
from ..enterprise.budgets import Limit, Offset
from ..enterprise.core import Actor, audit, checked_version, fail, one, rows, run
from ..sourcing.common import (
    Command,
    Key,
    Mutation,
    idem_args,
    packed,
    paged,
    public,
    replay,
    save_result,
)
from .models import DocumentInput, DocumentView, ExtractionView, Kind, Page
from .parsers import decode, parse_document

router = APIRouter(prefix="/documents", tags=["Documentos"])
portal = APIRouter(prefix="/supplier-portal/invoice-documents", tags=["Documentos del proveedor"])
MAX_BYTES = 2_097_152
BINARY_UPLOAD = {"requestBody": {"required": True, "content": {
    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
}}}
COLUMNS = "id,supplier_id,kind,related_id,supersedes_id,original_name,mime,size,sha256,status,version,created_at"
FileMetadata = Annotated[DocumentInput, Query()]


class UploadFingerprint(DocumentInput):
    sha256: str


class Suffix(StrEnum):
    PDF = ".pdf"
    XML = ".xml"
    JSON = ".json"


def file_name(name: str) -> str:
    name = PurePosixPath(name.replace("\\", "/")).name
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return (re.sub(r"[^a-zA-Z0-9._ -]", "_", ascii_name).strip(" .") or "documento")[:150]


def detect(name: str, blob: bytes) -> str:
    suffix = PurePosixPath(name).suffix.casefold()
    if suffix == Suffix.PDF and blob.startswith(b"%PDF-"):
        return "application/pdf"
    if suffix in {Suffix.XML, Suffix.JSON}:
        try:
            prefix = decode(blob).lstrip()
        except (UnicodeError, ValueError):
            fail(422, "utf8_required", "El documento estructurado debe ser UTF-8.")
        if suffix == Suffix.XML and prefix.startswith("<"):
            return "application/xml"
        if suffix == Suffix.JSON and prefix.startswith("{"):
            return "application/json"
    fail(415, "invalid_document_type", "El tipo de archivo debe coincidir con PDF, XML o JSON.")


async def read_upload(request: Request) -> bytes:
    announced = request.headers.get("content-length")
    if announced and (not announced.isdecimal() or len(announced) > 9 or int(announced) > MAX_BYTES):
        fail(413, "document_too_large", "El máximo es 2 MiB por documento.")
    data = bytearray()
    try:
        async with asyncio.timeout(8):
            async for chunk in request.stream():
                if len(data) + len(chunk) > MAX_BYTES:
                    fail(413, "document_too_large", "El máximo es 2 MiB por documento.")
                data.extend(chunk)
    except TimeoutError:
        fail(408, "upload_timeout", "Se agotó el tiempo de carga.")
    if not data:
        fail(422, "empty_document", "El documento está vacío.")
    return bytes(data)


def get_document(db: DB, actor: Actor, identifier: UUID, *, lock=False, content=False):
    selection = COLUMNS + (",content" if content else "")
    filter_supplier = " AND supplier_id=:supplier AND kind='INVOICE'" if actor.supplier_id else ""
    row = one(db, f"SELECT {selection} FROM ap_documents WHERE org_id=:org AND id=:id"
              + filter_supplier + (" FOR UPDATE" if lock else ""),
              org=actor.org_id, id=identifier, supplier=actor.supplier_id)
    if row is None:
        fail(404, "document_not_found", "No se encontró el documento.")
    return row


def verify_relations(db: DB, actor: Actor, data: DocumentInput):
    if data.supplier_id and not one(db, "SELECT id FROM suppliers WHERE org_id=:org AND id=:id",
                                    org=actor.org_id, id=data.supplier_id):
        fail(404, "supplier_not_found", "No se encontró el proveedor.")
    if data.kind == "INVOICE" and not data.supplier_id:
        fail(422, "supplier_required", "Seleccioná el proveedor del documento.")
    if data.supersedes_id:
        former = get_document(db, actor, data.supersedes_id)
        if (former["supplier_id"], former["kind"]) != (data.supplier_id, data.kind):
            fail(422, "invalid_document_parent", "La versión anterior debe tener el mismo proveedor y tipo.")
    sources = {
        "INVOICE": "SELECT supplier_id FROM purchase_orders WHERE org_id=:org AND id=:id AND issued_at IS NOT NULL",
        "ORDER": "SELECT supplier_id FROM purchase_orders WHERE org_id=:org AND id=:id",
        "QUOTATION": "SELECT supplier_id FROM quote_revisions WHERE org_id=:org AND id=:id",
        "RECEIPT": """SELECT o.supplier_id FROM goods_receipts g JOIN purchase_orders o
          ON o.org_id=g.org_id AND o.id=g.order_id WHERE g.org_id=:org AND g.id=:id""",
        "EXCEPTION": """SELECT i.supplier_id FROM ap_exceptions e JOIN ap_invoices i
          ON i.org_id=e.org_id AND i.id=e.invoice_id WHERE e.org_id=:org AND e.id=:id""",
    }
    if data.related_id:
        query = sources.get(data.kind)
        related = one(db, query, org=actor.org_id, id=data.related_id) if query else None
        if not related or related["supplier_id"] != data.supplier_id:
            fail(404, "document_relation_not_found", "No se encontró la relación documental para el proveedor.")


def store_document(db, actor, data, blob, key):
    name = file_name(data.name)
    mime = detect(name, blob)
    sha = hashlib.sha256(blob).hexdigest()
    payload = UploadFingerprint(**data.model_dump(), sha256=sha)
    args = idem_args(actor, "document.upload", actor.org_id, key, payload)
    run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:scope,0))",
        scope="document-upload:" + str(actor.org_id) + ":" + str(actor.user_id) + ":" + args["key"])
    if existing := replay(db, args):
        return existing
    verify_relations(db, actor, data)
    identifier = uuid4()
    inserted = one(db, """
        INSERT INTO ap_documents(org_id,id,supplier_id,kind,related_id,supersedes_id,original_name,mime,size,sha256,content,actor_id)
        VALUES (:org,:id,:supplier_id,:kind,:related_id,:supersedes_id,:name,:mime,:size,:sha,:blob,:actor)
        ON CONFLICT (org_id,supplier_id,sha256) DO NOTHING RETURNING id
    """, **actor.bindings(), **data.model_dump(exclude={"name"}), id=identifier, name=name, mime=mime,
        size=len(blob), sha=sha, blob=blob)
    if not inserted:
        other = one(db, """SELECT id FROM ap_documents WHERE org_id=:org
            AND supplier_id IS NOT DISTINCT FROM CAST(:supplier AS uuid) AND sha256=:sha""",
                    org=actor.org_id, supplier=data.supplier_id, sha=sha)
        fail(409, "duplicate_document", "Este proveedor ya tiene un archivo idéntico.",
             document_id=str(other["id"]))
    audit(db, actor, "ap.document.upload", "ap_document", identifier, new="RECEIVED",
          metadata={"version": 1, "kind": data.kind, "related_id": data.related_id})
    return save_result(db, args, Mutation(id=identifier, version=1, state="RECEIVED"))


@router.post("", status_code=201, openapi_extra=BINARY_UPLOAD)
async def upload(request: Request, data: FileMetadata, db: DB, actor: Principal, idempotency_key: Key) -> Mutation:
    actor.require("ap.write")
    return store_document(db, actor, data, await read_upload(request), idempotency_key)


@portal.post("", status_code=201, openapi_extra=BINARY_UPLOAD)
async def portal_upload(request: Request, data: FileMetadata, db: DB, actor: SupplierPrincipal,
                        idempotency_key: Key) -> Mutation:
    if data.kind != "INVOICE" or data.supplier_id not in (None, actor.supplier_id):
        fail(403, "forbidden", "El portal admite documentos de factura del propio proveedor.")
    return store_document(db, actor, data.model_copy(update={"supplier_id": actor.supplier_id}),
                          await read_upload(request), idempotency_key)


def list_documents(db, actor, limit, offset, kind=None, q="", state=None):
    return paged(rows(db, f"""SELECT {COLUMNS} FROM ap_documents
        WHERE org_id=:org AND (CAST(:supplier AS uuid) IS NULL OR (supplier_id=:supplier AND kind='INVOICE'))
          AND (CAST(:kind AS text) IS NULL OR kind=:kind)
          AND (CAST(:state AS text) IS NULL OR status=:state)
          AND original_name ILIKE '%' || :q || '%'
        ORDER BY created_at DESC,id LIMIT :limit OFFSET :offset""",
        org=actor.org_id, supplier=actor.supplier_id, kind=kind, state=state,
        q=q.strip(), limit=limit + 1, offset=offset), limit, offset)


@router.get("", response_model=Page[DocumentView])
def index(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0, kind: Kind | None = None,
          q: Annotated[str, Query(max_length=100)] = "", state: str | None = None):
    actor.require("ap.read")
    return list_documents(db, actor, limit, offset, kind, q, state)


@portal.get("", response_model=Page[DocumentView])
def portal_index(db: DB, actor: SupplierPrincipal, limit: Limit = 40, offset: Offset = 0):
    return list_documents(db, actor, limit, offset)


@router.get("/{document_id}", response_model=DocumentView)
def metadata(document_id: UUID, db: DB, actor: Principal):
    actor.require("ap.read")
    return public(get_document(db, actor, document_id))


@portal.get("/{document_id}", response_model=DocumentView)
def portal_metadata(document_id: UUID, db: DB, actor: SupplierPrincipal):
    return public(get_document(db, actor, document_id))


def attachment(db, actor, document_id):
    record = get_document(db, actor, document_id, content=True)
    extension = PurePosixPath(record["original_name"]).suffix.casefold()
    return Response(record["content"], media_type="application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="{document_id}{extension}"',
        "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox",
    })


@router.get("/{document_id}/download", response_class=Response)
def download(document_id: UUID, db: DB, actor: Principal):
    actor.require("ap.read")
    return attachment(db, actor, document_id)


@portal.get("/{document_id}/download", response_class=Response)
def portal_download(document_id: UUID, db: DB, actor: SupplierPrincipal):
    return attachment(db, actor, document_id)


@router.get("/{document_id}/extraction", response_model=ExtractionView | None)
def extraction(document_id: UUID, db: DB, actor: Principal):
    actor.require("ap.read")
    get_document(db, actor, document_id)
    return public(one(db, """SELECT document_version,status,method,result,created_at FROM ap_extractions
                             WHERE org_id=:org AND document_id=:id ORDER BY document_version DESC LIMIT 1""",
                      org=actor.org_id, id=document_id))


@router.post("/{document_id}/extract")
def extract(document_id: UUID, data: Command, db: DB, actor: Principal, idempotency_key: Key) -> Mutation:
    actor.require("ap.write")
    document = get_document(db, actor, document_id, lock=True, content=True)
    args = idem_args(actor, "document.extract", document_id, idempotency_key, data)
    if saved := replay(db, args):
        return saved
    checked_version(document["version"], data.version)
    if document["status"] == "VERIFIED":
        fail(409, "verified_document", "El documento verificado conserva su extracción.")
    state, method, result = parse_document(document["mime"], document["content"])
    version = data.version + 1
    run(db, """INSERT INTO ap_extractions(org_id,document_id,document_version,actor_id,status,method,result)
       VALUES (:org,:id,:version,:actor,:state,:method,CAST(:result AS jsonb))""", **actor.bindings(),
        id=document_id, version=version, state=state, method=method, result=packed(result.model_dump()))
    run(db, "UPDATE ap_documents SET status=:state,version=:version WHERE org_id=:org AND id=:id",
        org=actor.org_id, id=document_id, state=state, version=version)
    audit(db, actor, "ap.document.extract", "ap_document", document_id, document["status"], state,
          metadata={"method": method, "version": version, "issue_count": len(result.issues)})
    return save_result(db, args, Mutation(id=document_id, version=version, state=state))
