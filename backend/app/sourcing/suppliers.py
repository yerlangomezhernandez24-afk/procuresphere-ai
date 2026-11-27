from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Query
from pydantic import Field, StringConstraints
from sqlalchemy.orm import Session

from ..enterprise.auth import DB, HASHER, APIModel, Email, Name, Password, Principal
from ..enterprise.budgets import Limit, Offset
from ..enterprise.contracts import Currency, Version
from ..enterprise.core import Actor, audit, checked_version, fail, one, rows, run
from .common import Command, Label, Notes, Page, Record, different, packed, paged, public
from .views import SupplierPage, SupplierState, SupplierView

router = APIRouter(prefix="/suppliers", tags=["suppliers"])
Action = Literal["submit", "qualify", "suspend", "block", "reactivate", "archive"]
TARGETS = {
    "submit": ({"DRAFT"}, "PENDING_REVIEW", "supplier.write"),
    "qualify": ({"PENDING_REVIEW"}, "ACTIVE", "supplier.review"),
    "suspend": ({"ACTIVE"}, "SUSPENDED", "supplier.review"),
    "block": ({"ACTIVE", "PENDING_REVIEW", "SUSPENDED"}, "BLOCKED", "supplier.review"),
    "reactivate": ({"SUSPENDED", "BLOCKED"}, "ACTIVE", "supplier.review"),
    "archive": ({"DRAFT", "ACTIVE", "SUSPENDED", "BLOCKED"}, "ARCHIVED", "supplier.review"),
}


class Contact(APIModel):
    name: Name
    email: Email
    phone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=4, max_length=35)]


class Document(APIModel):
    title: Label
    kind: Literal["REGISTRATION", "CAPABILITY", "INSURANCE", "OTHER"]
    reference: Label


class SupplierInput(APIModel):
    code: Annotated[str, StringConstraints(pattern=r"^[A-Z0-9-]{2,32}$")]
    legal_name: Label
    trade_name: Label
    tax_id: Label
    country: Annotated[str, StringConstraints(pattern=r"^[A-Z]{2}$")]
    currency: Currency
    categories: list[Label] = Field(default_factory=list, max_length=20)
    contacts: list[Contact] = Field(default_factory=list, max_length=20)
    documents: list[Document] = Field(default_factory=list, max_length=20)
    commercial_terms: Notes = ""
    delivery_terms: Notes = ""
    payment_terms: Notes = ""

    def profile(self) -> str:
        return packed(self.model_dump(include={"categories", "contacts", "documents", "commercial_terms",
                                              "delivery_terms", "payment_terms"}))


class SupplierEdit(SupplierInput):
    version: Version


class ExternalAccount(APIModel):
    name: Name
    email: Email
    password: Password


def supplier(db: Session, org: UUID, id: UUID, *, lock: str = ""):
    item = one(db, "SELECT * FROM suppliers WHERE org_id=:org AND id=:id " + lock, org=org, id=id)
    if item is None:
        fail(404, "supplier_not_found", "No se encontró el proveedor.")
    return item


def eligible_supplier(db: Session, org: UUID, id: UUID):
    item = supplier(db, org, id, lock="FOR SHARE")
    if item["state"] != "ACTIVE":
        fail(409, "supplier_not_eligible", "El proveedor requiere estado activo y homologación.")
    return item


def snapshot(db: Session, actor: Actor, item, reason: str | None):
    run(db, """
        INSERT INTO supplier_revisions(org_id,supplier_id,version,actor_id,state,reason,snapshot)
        VALUES (:org,:id,:version,:actor,:state,:reason,CAST(:snapshot AS jsonb))
    """, **actor.bindings(), id=item["id"], version=item["version"], state=item["state"],
        reason=reason, snapshot=packed(item))


def related(db: Session, org: UUID, supplier_id: UUID) -> dict:
    bindings = {"org": org, "supplier": supplier_id}
    purchase_orders = rows(db, """
        SELECT id,number,state,expected_on,total,currency FROM purchase_orders
        WHERE org_id=:org AND supplier_id=:supplier ORDER BY updated_at DESC LIMIT 20
    """, **bindings)
    offers = rows(db, """
        SELECT q.id,q.rfq_id,q.state,q.revision,q.total,q.currency FROM quote_revisions q
        JOIN rfqs r ON r.org_id=q.org_id AND r.id=q.rfq_id
        WHERE q.org_id=:org AND q.supplier_id=:supplier AND q.state<>'DRAFT'
          AND r.state IN ('CLOSED','EVALUATING','AWARDED')
        ORDER BY q.submitted_at DESC NULLS LAST LIMIT 20
    """, **bindings)
    deliveries = rows(db, """
        SELECT g.id,g.order_id,g.delivery_reference,g.received_at
        FROM goods_receipts g JOIN purchase_orders p ON p.org_id=g.org_id AND p.id=g.order_id
        WHERE g.org_id=:org AND p.supplier_id=:supplier ORDER BY g.received_at DESC LIMIT 20
    """, **bindings)
    metrics = one(db, """
        SELECT count(*) FILTER(WHERE p.issued_at IS NOT NULL) AS issued,
          count(*) FILTER(WHERE p.state='FULLY_RECEIVED' OR (p.state='CLOSED' AND NOT EXISTS (
            SELECT 1 FROM purchase_order_lines l WHERE l.org_id=p.org_id AND l.order_id=p.id
              AND l.accepted<l.quantity))) AS fulfilled,
          count(*) FILTER(WHERE p.state='PARTIALLY_RECEIVED') AS partial,
          (SELECT count(*) FROM rfq_invitations WHERE org_id=:org AND supplier_id=:supplier) AS invitations,
          (SELECT sum(l.rejected) FROM purchase_order_lines l JOIN purchase_orders o
           ON o.org_id=l.org_id AND o.id=l.order_id WHERE o.org_id=:org AND o.supplier_id=:supplier) AS rejected,
          (SELECT count(*) FROM goods_receipts g JOIN purchase_orders o ON o.org_id=g.org_id AND o.id=g.order_id
           WHERE o.org_id=:org AND o.supplier_id=:supplier AND (g.received_at AT TIME ZONE 'UTC')::date>o.expected_on) AS late_receipts
        FROM purchase_orders p WHERE p.org_id=:org AND p.supplier_id=:supplier
    """, **bindings)
    return {"orders": purchase_orders, "quotes": offers, "receipts": deliveries, "metrics": metrics}


@router.get("", response_model=SupplierPage)
def list_suppliers(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0,
                   q: Annotated[str, Query(max_length=100)] = "", state: SupplierState | None = None,
                   sort: Literal["name", "recent"] = "name") -> Page:
    actor.require("procurement.read")
    ordering = "legal_name,id" if sort == "name" else "updated_at DESC,id"
    return paged(rows(db, f"""
        SELECT id,code,legal_name,trade_name,country,currency,state,version FROM suppliers
        WHERE org_id=:org AND (CAST(:state AS text) IS NULL OR state=:state)
          AND (legal_name ILIKE '%' || :q || '%' OR trade_name ILIKE '%' || :q || '%' OR code ILIKE '%' || :q || '%')
        ORDER BY {ordering} LIMIT :limit OFFSET :offset
    """, org=actor.org_id, state=state, q=q.strip(), limit=limit+1, offset=offset), limit, offset)


@router.get("/{supplier_id}")
def get_supplier(supplier_id: UUID, db: DB, actor: Principal) -> Record:
    actor.require("procurement.read")
    return public({"supplier": supplier(db, actor.org_id, supplier_id),
                   **related(db, actor.org_id, supplier_id)})


@router.get("/{supplier_id}/history")
def history_supplier(supplier_id: UUID, db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0) -> Page:
    actor.require("procurement.read")
    supplier(db, actor.org_id, supplier_id)
    return paged(rows(db, """
        SELECT r.version,r.state,r.reason,r.snapshot,r.created_at,u.name AS actor
        FROM supplier_revisions r JOIN users u ON u.id=r.actor_id
        WHERE r.org_id=:org AND r.supplier_id=:id ORDER BY r.version DESC LIMIT :limit OFFSET :offset
    """, org=actor.org_id, id=supplier_id, limit=limit+1, offset=offset), limit, offset)


def master_fields(data: SupplierInput):
    return {**data.model_dump(include={"code", "legal_name", "trade_name", "tax_id", "country", "currency"}),
            "profile": data.profile()}


def unique_supplier(db: DB, actor: Actor, data: SupplierInput, id: UUID):
    run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:key,0))", key=f"supplier:{actor.org_id}")
    duplicate = one(db, """
        SELECT id FROM suppliers WHERE org_id=:org AND id<>:id
          AND (code=:code OR (tax_id=:tax_id AND country=:country)) LIMIT 1
    """, org=actor.org_id, id=id, code=data.code, tax_id=data.tax_id, country=data.country)
    if duplicate:
        fail(409, "supplier_duplicate", "El código o identificación fiscal ya está registrado.")


@router.post("", status_code=201, response_model=SupplierView)
def create_supplier(data: SupplierInput, db: DB, actor: Principal) -> Record:
    actor.require("supplier.write")
    id = uuid4()
    unique_supplier(db, actor, data, id)
    item = one(db, """
        INSERT INTO suppliers(org_id,id,code,legal_name,trade_name,tax_id,country,currency,profile,created_by)
        VALUES (:org,:id,:code,:legal_name,:trade_name,:tax_id,:country,:currency,CAST(:profile AS jsonb),:actor)
        RETURNING *
    """, **actor.bindings(), id=id, **master_fields(data))
    snapshot(db, actor, item, None)
    audit(db, actor, "supplier.created", "supplier", id, new="DRAFT")
    return public(item)


@router.put("/{supplier_id}", response_model=SupplierView)
def edit_supplier(supplier_id: UUID, data: SupplierEdit, db: DB, actor: Principal) -> Record:
    actor.require("supplier.write")
    unique_supplier(db, actor, data, supplier_id)
    item = supplier(db, actor.org_id, supplier_id, lock="FOR UPDATE")
    checked_version(item["version"], data.version)
    if item["state"] == "ARCHIVED":
        fail(409, "invalid_state_transition", "Un proveedor archivado conserva su historial.")
    if item["state"] != "DRAFT" and (item["tax_id"], item["country"]) != (data.tax_id, data.country):
        fail(409, "supplier_identity_locked", "La identidad fiscal quedó fijada al enviar a revisión.")
    revised = one(db, """
        UPDATE suppliers SET code=:code,legal_name=:legal_name,trade_name=:trade_name,tax_id=:tax_id,
          country=:country,currency=:currency,profile=CAST(:profile AS jsonb),version=version+1,updated_at=now()
        WHERE org_id=:org AND id=:id RETURNING *
    """, org=actor.org_id, id=supplier_id, **master_fields(data))
    snapshot(db, actor, revised, None)
    audit(db, actor, "supplier.updated", "supplier", supplier_id, item["state"], revised["state"])
    return public(revised)


@router.post("/{supplier_id}/lifecycle/{action}", response_model=SupplierView)
def change_supplier(supplier_id: UUID, action: Action, data: Command, db: DB, actor: Principal) -> Record:
    allowed, target, permission = TARGETS[action]
    actor.require(permission)
    item = supplier(db, actor.org_id, supplier_id, lock="FOR UPDATE")
    checked_version(item["version"], data.version)
    if item["state"] not in allowed:
        fail(409, "invalid_state_transition", "El estado actual no permite esa transición.")
    if action != "submit" and not data.reason:
        fail(422, "reason_required", "Registrá la justificación de esta decisión.")
    if target == "ACTIVE":
        different(item["created_by"], actor.user_id, "La homologación requiere una identidad distinta de quien creó el proveedor.")
        if not item["profile"]["documents"]:
            fail(409, "qualification_required", "Agregá al menos un metadato de homologación.")
    revised = one(db, """
        UPDATE suppliers SET state=:state,version=version+1,updated_at=now() WHERE org_id=:org AND id=:id RETURNING *
    """, org=actor.org_id, id=supplier_id, state=target)
    snapshot(db, actor, revised, data.reason)
    audit(db, actor, "supplier." + action, "supplier", supplier_id, item["state"], target,
          metadata={"reason": data.reason, "version": revised["version"]})
    return public(revised)


@router.post("/{supplier_id}/accounts", status_code=201)
def provision(supplier_id: UUID, data: ExternalAccount, db: DB, actor: Principal) -> Record:
    actor.require("supplier.accounts")
    supplier(db, actor.org_id, supplier_id)
    if not data.email.endswith(".test"):
        fail(422, "synthetic_account_required", "Para este entorno usá un correo sintético .test.")
    id = uuid4()
    created = run(db, """
        INSERT INTO users(id,email,name,password_hash,principal_kind)
        VALUES (:id,:email,:name,:password,'supplier') ON CONFLICT(email) DO NOTHING RETURNING id
    """, id=id, name=data.name, email=data.email, password=HASHER.hash(data.password)).scalar_one_or_none()
    if created is None:
        fail(409, "account_unavailable", "No se pudo aprovisionar esa cuenta.")
    run(db, "INSERT INTO supplier_memberships(org_id,user_id,supplier_id) VALUES (:org,:user,:supplier)",
        org=actor.org_id, user=id, supplier=supplier_id)
    audit(db, actor, "supplier.account_created", "supplier", supplier_id, metadata={"account_id": str(id)})
    return {"id": str(id), "name": data.name, "email": data.email, "active": True}


@router.get("/{supplier_id}/accounts")
def list_accounts(supplier_id: UUID, db: DB, actor: Principal) -> list[Record]:
    actor.require("supplier.accounts")
    supplier(db, actor.org_id, supplier_id)
    return public(rows(db, """
        SELECT u.id,u.name,u.email,m.active FROM supplier_memberships m JOIN users u ON u.id=m.user_id
        WHERE m.org_id=:org AND m.supplier_id=:supplier ORDER BY u.name,u.id LIMIT 100
    """, org=actor.org_id, supplier=supplier_id))
