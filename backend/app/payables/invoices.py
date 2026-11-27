import unicodedata
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Query

from ..automation.events import INVOICE_VALIDATED, emit
from ..enterprise.auth import DB, Principal, SupplierPrincipal
from ..enterprise.budgets import Limit, Offset
from ..enterprise.contracts import MAX_TOTAL
from ..enterprise.core import audit, checked_version, fail, one, rows, run
from ..sourcing.common import (
    Command,
    Key,
    Mutation,
    idem_args,
    money,
    packed,
    paged,
    public,
    replay,
    require_state,
    save_result,
)
from ..sourcing.orders import find_order
from .documents import get_document
from .models import (
    CaseView,
    InvoiceDetail,
    InvoiceEdit,
    InvoiceInput,
    InvoiceState,
    InvoiceView,
    Page,
)

router = APIRouter(prefix="/invoices", tags=["Facturas"])
portal = APIRouter(prefix="/supplier-portal/invoices", tags=["Facturas del proveedor"])
FINAL = {"SIMULATED_READY", "REJECTED"}
ORDER_STATES = {"ISSUED", "ACKNOWLEDGED", "PARTIALLY_RECEIVED", "FULLY_RECEIVED", "CLOSED"}
COLUMNS = """i.id,i.order_id,o.number AS order_number,i.supplier_id,s.trade_name AS supplier,i.invoice_number,
    i.fiscal_key,i.issued_on,i.due_on,i.currency,i.terms,i.document_id,i.reported_total,i.subtotal,i.discount,
    i.tax,i.total,i.status,i.version,i.content_version,i.current_run_id,i.created_at"""
JOIN = """FROM ap_invoices i JOIN purchase_orders o ON o.org_id=i.org_id AND o.id=i.order_id
    JOIN suppliers s ON s.org_id=i.org_id AND s.id=i.supplier_id"""
CASE_COLUMNS = """e.id,e.invoice_id,i.invoice_number,e.code,e.invoice_position,e.candidate_id,
    e.severity,e.state,e.owner_id,u.name AS owner,e.evidence,e.version,e.updated_at"""
CASE_JOIN = """FROM ap_exceptions e JOIN ap_invoices i ON i.org_id=e.org_id AND i.id=e.invoice_id
    LEFT JOIN users u ON u.id=e.owner_id"""
RUN_COLUMNS = "id,invoice_revision,order_version,policy_version,status,result,correlation_id,created_at"


def invoice_row(db, actor, identifier, lock=False):
    row = one(db, "SELECT * FROM ap_invoices WHERE org_id=:org AND id=:id" + (" FOR UPDATE" if lock else ""),
              org=actor.org_id, id=identifier)
    if row is None:
        fail(404, "invoice_not_found", "No se encontró la factura.")
    return row


def locked_invoice(db, actor, identifier):
    current = invoice_row(db, actor, identifier)
    order = find_order(db, actor.org_id, current["order_id"], lock=True)
    return invoice_row(db, actor, identifier, lock=True), order


def invoice_lines(db, actor, invoice):
    return rows(db, """SELECT position,order_position,item_code,description,unit,quantity,unit_cost,discount_rate,tax_rate,
                       base,discount,extra,net,tax,total FROM ap_invoice_lines
                       WHERE org_id=:org AND invoice_id=:id AND revision=:revision ORDER BY position""",
                org=actor.org_id, id=invoice["id"], revision=invoice["content_version"])


def read_match(db, actor, invoice):
    if not invoice["current_run_id"]:
        return None
    return one(db, f"SELECT {RUN_COLUMNS} FROM ap_match_runs WHERE org_id=:org AND id=:id",
               org=actor.org_id, id=invoice["current_run_id"])


def activity(db, actor, resource, identifier):
    return rows(db, """SELECT a.id,a.action,u.name AS actor,a.metadata,a.correlation_id,a.occurred_at
                         FROM audit_events a JOIN users u ON u.id=COALESCE(a.actor_id,a.supplier_actor_id)
                         WHERE a.org_id=:org AND a.resource=:resource AND a.resource_id=:id
                         ORDER BY a.occurred_at DESC,a.id LIMIT 100""",
                org=actor.org_id, resource=resource, id=identifier)


def release_allocations(db, actor, identifier):
    run(db, """WITH released AS (
        UPDATE ap_receipt_allocations SET released_at=clock_timestamp()
        WHERE org_id=:org AND invoice_id=:id AND released_at IS NULL
        RETURNING receipt_id,order_position,quantity
      ), totals AS (SELECT receipt_id,order_position,sum(quantity) AS qty FROM released GROUP BY receipt_id,order_position)
      UPDATE goods_receipt_lines g SET ap_allocated=g.ap_allocated-t.qty
      FROM totals t WHERE g.org_id=:org AND g.receipt_id=t.receipt_id AND g.position=t.order_position""",
        org=actor.org_id, id=identifier)


def normalized(number):
    value = "".join(letter for letter in unicodedata.normalize("NFKC", number).upper() if letter.isalnum())
    if not value or len(value) > 150:
        fail(422, "invalid_invoice_number", "Ingresá un identificador alfanumérico de factura.")
    return value


def line_amounts(line):
    base = money(line.quantity * line.unit_cost)
    discount = money(base * line.discount_rate / 100)
    net = base - discount + line.extra
    tax = money(net * line.tax_rate / 100)
    return {"base": base, "discount": discount, "net": net, "tax": tax, "total": net + tax}


def amounts(data):
    lines = [line_amounts(line) for line in data.lines]
    subtotal = sum(calc["base"] + line.extra for calc, line in zip(lines, data.lines, strict=True))
    total = sum(line["total"] for line in lines)
    if subtotal > MAX_TOTAL or total > MAX_TOTAL or any(not line["total"] for line in lines):
        fail(422, "invoice_amount_out_of_range", "Las líneas requieren importes positivos dentro del rango.")
    return lines, {"subtotal": subtotal, "discount": sum(line["discount"] for line in lines),
                   "tax": sum(line["tax"] for line in lines), "total": total}


def check_sources(db, actor, data, order, current=None):
    if order["state"] not in ORDER_STATES:
        fail(409, "invalid_order", "La factura requiere una orden emitida vigente.")
    if data.document_id:
        doc = get_document(db, actor, data.document_id, lock=True)
        if doc["supplier_id"] != order["supplier_id"] or doc["kind"] != "INVOICE" or doc["related_id"] not in (None, order["id"]):
            fail(422, "invalid_invoice_document", "El documento debe corresponder al proveedor y la orden.")
        if current and current["document_id"] and doc["id"] != current["document_id"] and doc["supersedes_id"] != current["document_id"]:
            fail(409, "document_revision_required", "Vinculá una versión que sustituya al documento anterior.")
        prior = one(db, """SELECT invoice_id FROM ap_invoice_revisions WHERE org_id=:org AND source->>'document_id'=:id
                           AND (CAST(:current AS uuid) IS NULL OR invoice_id<>:current) LIMIT 1""",
                    org=actor.org_id, id=str(doc["id"]), current=current["id"] if current else None)
        if prior:
            fail(409, "document_already_invoiced", "El documento ya pertenece a otro expediente.")
    elif current and current["document_id"]:
        fail(409, "document_required", "Conservá o sustituí el documento original.")
    requested = {line.order_position for line in data.lines if line.order_position is not None}
    available = {row["position"] for row in rows(db, """SELECT position FROM purchase_order_lines
        WHERE org_id=:org AND order_id=:id""", org=actor.org_id, id=order["id"])}
    if requested - available:
        fail(422, "invalid_order_position", "La posición seleccionada no está en la orden.")


def save_revision(db, actor, data, identifier, revision, calculations, reason=None):
    values = {**actor.bindings(), "id": identifier, "revision": revision, "order": data.order_id}
    source = data.model_dump(exclude={"version", "reason"}, mode="json")
    run(db, """INSERT INTO ap_invoice_revisions(org_id,invoice_id,revision,actor_id,source,reason)
              VALUES (:org,:id,:revision,:actor,CAST(:source AS jsonb),:reason)""",
        **values, source=packed(source), reason=reason)
    for position, (line, calc) in enumerate(zip(data.lines, calculations, strict=True), 1):
        run(db, """INSERT INTO ap_invoice_lines(org_id,invoice_id,revision,position,order_id,order_position,item_code,
           description,unit,quantity,unit_cost,discount_rate,tax_rate,base,discount,extra,net,tax,total)
           VALUES (:org,:id,:revision,:position,:order,:order_position,:item_code,:description,:unit,
                   :quantity,:unit_cost,:discount_rate,:tax_rate,:base,:discount,:extra,:net,:tax,:total)""",
            **values, position=position, **line.model_dump(), **calc)


@router.get("", response_model=Page[InvoiceView])
def index(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0, status: InvoiceState | None = None,
          supplier_id: UUID | None = None, q: Annotated[str, Query(max_length=100)] = ""):
    actor.require("ap.read")
    return paged(rows(db, f"""SELECT {COLUMNS} {JOIN}
      WHERE i.org_id=:org AND (CAST(:status AS text) IS NULL OR i.status=:status)
        AND (CAST(:supplier AS uuid) IS NULL OR i.supplier_id=:supplier)
        AND (i.invoice_number ILIKE '%'||:q||'%' OR s.trade_name ILIKE '%'||:q||'%' OR CAST(o.number AS text)=:q)
      ORDER BY i.created_at DESC,i.id LIMIT :limit OFFSET :offset""",
        org=actor.org_id, status=status, supplier=supplier_id, q=q.strip(), limit=limit+1, offset=offset), limit, offset)


@portal.get("", response_model=Page[InvoiceView])
def portal_index(db: DB, actor: SupplierPrincipal, limit: Limit = 40, offset: Offset = 0):
    return paged(rows(db, f"""SELECT {COLUMNS} {JOIN}
      WHERE i.org_id=:org AND i.supplier_id=:supplier ORDER BY i.created_at DESC,i.id LIMIT :limit OFFSET :offset""",
        org=actor.org_id, supplier=actor.supplier_id, limit=limit+1, offset=offset), limit, offset)


@portal.get("/{invoice_id}", response_model=InvoiceView)
def portal_detail(invoice_id: UUID, db: DB, actor: SupplierPrincipal):
    row = one(db, f"SELECT {COLUMNS} {JOIN} WHERE i.org_id=:org AND i.id=:id AND i.supplier_id=:supplier",
              org=actor.org_id, id=invoice_id, supplier=actor.supplier_id)
    if row is None:
        fail(404, "invoice_not_found", "No se encontró la factura.")
    return public(row)


@router.get("/{invoice_id}", response_model=InvoiceDetail)
def detail(invoice_id: UUID, db: DB, actor: Principal):
    actor.require("ap.read")
    row = invoice_row(db, actor, invoice_id)
    values = {"org": actor.org_id, "id": invoice_id}
    invoice = one(db, f"SELECT {COLUMNS} {JOIN} WHERE i.org_id=:org AND i.id=:id", **values)
    found = read_match(db, actor, row)
    order = find_order(db, actor.org_id, row["order_id"])
    return public({"invoice": invoice, "lines": invoice_lines(db, actor, row),
                   "document": get_document(db, actor, row["document_id"]) if row["document_id"] else None,
                   "current_match": found, "stale": bool(found and row["status"] not in FINAL and
                   (found["order_version"] != order["version"] or found["invoice_revision"] != row["content_version"])),
                   "exceptions": rows(db, f"SELECT {CASE_COLUMNS} {CASE_JOIN} WHERE e.org_id=:org AND e.invoice_id=:id ORDER BY e.updated_at DESC", **values),
                   "decisions": rows(db, """SELECT d.id,d.match_id,d.decision,d.reason,u.name AS actor,d.correlation_id,d.created_at
                     FROM ap_financial_decisions d JOIN users u ON u.id=d.actor_id
                     WHERE d.org_id=:org AND d.invoice_id=:id ORDER BY d.created_at DESC""", **values),
                   "activity": activity(db, actor, "ap_invoice", invoice_id)})


@router.post("", status_code=201)
def create(data: InvoiceInput, db: DB, actor: Principal, idempotency_key: Key) -> Mutation:
    actor.require("ap.write")
    order = find_order(db, actor.org_id, data.order_id, lock=True)
    args = idem_args(actor, "invoice.create", actor.org_id, idempotency_key, data)
    run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:scope,0))",
        scope=f"invoice-create:{actor.org_id}:{actor.user_id}:{args['key']}")
    if saved := replay(db, args):
        return saved
    check_sources(db, actor, data, order)
    calculations, totals = amounts(data)
    identifier = uuid4()
    inserted = one(db, """INSERT INTO ap_invoices(org_id,id,supplier_id,order_id,document_id,invoice_number,normalized_number,
                    fiscal_key,issued_on,due_on,currency,subtotal,discount,tax,total,reported_total,terms,created_by)
          VALUES (:org,:id,:supplier,:order_id,:document_id,:invoice_number,:norm,:fiscal,:issued_on,:due_on,:currency,
                  :subtotal,:discount,:tax,:total,:reported_total,:terms,:actor)
          ON CONFLICT DO NOTHING RETURNING id""", **actor.bindings(), id=identifier, supplier=order["supplier_id"],
          norm=normalized(data.invoice_number), fiscal=normalized(data.fiscal_key) if data.fiscal_key else None,
          **data.model_dump(exclude={"lines", "fiscal_key"}), **totals)
    if not inserted:
        fail(409, "duplicate_invoice", "El proveedor ya tiene un expediente con ese número, clave o documento.")
    save_revision(db, actor, data, identifier, 1, calculations)
    audit(db, actor, "ap.invoice.create", "ap_invoice", identifier, new="DRAFT",
          metadata={"version": 1, "order_id": order["id"]})
    return save_result(db, args, Mutation(id=identifier, version=1, state="DRAFT"))


@router.put("/{invoice_id}")
def edit(invoice_id: UUID, data: InvoiceEdit, db: DB, actor: Principal, idempotency_key: Key) -> Mutation:
    actor.require("ap.write")
    current, order = locked_invoice(db, actor, invoice_id)
    args = idem_args(actor, "invoice.edit", invoice_id, idempotency_key, data)
    if saved := replay(db, args):
        return saved
    checked_version(current["version"], data.version)
    if current["status"] in FINAL:
        fail(409, "closed_invoice", "La decisión final conserva el expediente y sus asignaciones.")
    if (data.order_id, normalized(data.invoice_number), normalized(data.fiscal_key) if data.fiscal_key else None) != (
            current["order_id"], current["normalized_number"], current["fiscal_key"]):
        fail(409, "immutable_invoice_identity", "La orden, el número y la clave identifican el expediente.")
    check_sources(db, actor, data, order, current)
    calculations, totals = amounts(data)
    release_allocations(db, actor, invoice_id)
    version, revision = data.version + 1, current["content_version"] + 1
    run(db, """UPDATE ap_invoices SET document_id=:document_id,invoice_number=:invoice_number,issued_on=:issued_on,
       due_on=:due_on,currency=:currency,subtotal=:subtotal,discount=:discount,tax=:tax,total=:total,
       reported_total=:reported_total,terms=:terms,status='DRAFT',version=:version,
       content_version=:revision,current_run_id=NULL,updated_at=clock_timestamp() WHERE org_id=:org AND id=:id""",
        org=actor.org_id, id=invoice_id, version=version, revision=revision,
        **data.model_dump(exclude={"lines", "fiscal_key", "order_id", "version", "reason"}), **totals)
    save_revision(db, actor, data, invoice_id, revision, calculations, data.reason)
    audit(db, actor, "ap.invoice.edit", "ap_invoice", invoice_id, current["status"], "DRAFT",
          metadata={"version": version, "revision": revision, "reason": data.reason,
                    "superseded_match": current["current_run_id"]})
    return save_result(db, args, Mutation(id=invoice_id, version=version, state="DRAFT"))


@router.post("/{invoice_id}/validate")
def validate(invoice_id: UUID, data: Command, db: DB, actor: Principal, idempotency_key: Key) -> Mutation:
    actor.require("ap.write")
    current, _ = locked_invoice(db, actor, invoice_id)
    args = idem_args(actor, "invoice.validate", invoice_id, idempotency_key, data)
    if saved := replay(db, args):
        return saved
    checked_version(current["version"], data.version)
    require_state(current["status"], {"DRAFT"})
    if current["total"] != current["reported_total"]:
        fail(422, "invoice_total_mismatch", "El total declarado no coincide con los importes de las líneas.",
             computed=str(current["total"]))
    if not current["document_id"]:
        fail(409, "invoice_document_required", "Adjuntá un documento de factura antes de validar.")
    document = get_document(db, actor, current["document_id"], lock=True)
    if document["status"] not in {"EXTRACTED", "REVIEW_REQUIRED", "VERIFIED"} and not (
            document["status"] == "UNSUPPORTED" and document["mime"] == "application/pdf" and data.reason):
        fail(409, "invoice_document_invalid", "Extraé un documento válido o justificá la revisión manual de un PDF escaneado.")
    if not data.reason:
        fail(422, "review_reason_required", "Dejá constancia de la revisión humana de los datos y del documento.")
    if document["status"] != "VERIFIED":
        run(db, "UPDATE ap_documents SET status='VERIFIED',version=version+1 WHERE org_id=:org AND id=:id",
            org=actor.org_id, id=document["id"])
        audit(db, actor, "ap.document.verify", "ap_document", document["id"], document["status"], "VERIFIED",
              metadata={"version": document["version"] + 1, "invoice_id": invoice_id})
    version = data.version + 1
    run(db, "UPDATE ap_invoices SET status='VALIDATED',version=:version,updated_at=clock_timestamp() WHERE org_id=:org AND id=:id",
        org=actor.org_id, id=invoice_id, version=version)
    audit(db, actor, "ap.invoice.validate", "ap_invoice", invoice_id, "DRAFT", "VALIDATED",
          metadata={"version": version, "reason": data.reason, "document_id": document["id"]})
    emit(db, actor, INVOICE_VALIDATED, invoice_id, version)
    return save_result(db, args, Mutation(id=invoice_id, version=version, state="VALIDATED"))


@router.get("/{invoice_id}/exceptions", response_model=list[CaseView])
def invoice_cases(invoice_id: UUID, db: DB, actor: Principal):
    actor.require("ap.read")
    invoice_row(db, actor, invoice_id)
    return public(rows(db, f"""SELECT {CASE_COLUMNS} {CASE_JOIN} WHERE e.org_id=:org AND e.invoice_id=:id
                              ORDER BY e.state,e.updated_at DESC""", org=actor.org_id, id=invoice_id))
