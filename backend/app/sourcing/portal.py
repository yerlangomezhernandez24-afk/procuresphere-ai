from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter
from pydantic import Field

from ..enterprise.auth import DB, APIModel, SupplierPrincipal
from ..enterprise.budgets import Limit, Offset
from ..enterprise.contracts import MAX_TOTAL, UnitCost, Version
from ..enterprise.core import audit, checked_version, fail, one, rows
from .common import (
    Command,
    Key,
    Mutation,
    Notes,
    Page,
    Record,
    idem_args,
    money,
    packed,
    paged,
    public,
    replay,
    require_state,
    save_result,
)
from .rfqs import invited, require_window
from .suppliers import eligible_supplier, supplier
from .views import PortalInvitations, PortalProfile, PortalRfq, QuotePage, QuoteView

router = APIRouter(prefix="/supplier-portal", tags=["supplier portal"])
Percent = Annotated[Decimal, Field(ge=0, le=100, max_digits=5, decimal_places=2)]
Charge = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]


class PriceInput(APIModel):
    position: int = Field(ge=1, le=50)
    unit_cost: UnitCost
    discount: Percent = Decimal(0)
    tax: Percent = Decimal(0)
    extra: Charge = Decimal(0)


class QuoteInput(APIModel):
    lines: list[PriceInput] = Field(min_length=1, max_length=50)
    lead_days: int = Field(gt=0, le=730)
    valid_until: date
    terms: Notes = ""
    comments: Notes = ""


class QuoteEdit(QuoteInput):
    version: Version


def priced_lines(rfq_lines: list, offerings: list[PriceInput]) -> tuple[list, Decimal]:
    prices = {price.position: price for price in offerings}
    if len(prices) != len(offerings) or set(prices) != {line["position"] for line in rfq_lines}:
        fail(422, "incompatible_quotation", "La oferta debe cubrir cada línea publicada una vez.")
    lines, total = [], Decimal(0)
    for item in rfq_lines:
        price = prices[item["position"]]
        base = money(Decimal(item["quantity"]) * price.unit_cost)
        discount_amount = money(base * price.discount / 100)
        taxable = base - discount_amount + price.extra
        tax_amount = money(taxable * price.tax / 100)
        line_total = money(taxable + tax_amount)
        if line_total <= 0:
            fail(422, "invalid_line_amount", "Cada línea ofertada debe tener importe positivo.")
        lines.append({**item, **price.model_dump(), "base": base, "discount_amount": discount_amount,
                      "tax_amount": tax_amount, "total": line_total})
        total += line_total
    if total > MAX_TOTAL:
        fail(422, "invalid_quotation_amount", "La oferta excede la precisión disponible.")
    return lines, total


def scoped_quote(db: DB, actor: SupplierPrincipal, id: UUID):
    result = one(db, "SELECT * FROM quote_revisions WHERE org_id=:org AND supplier_id=:supplier AND id=:id",
                 org=actor.org_id, supplier=actor.supplier_id, id=id)
    if result is None:
        fail(404, "quotation_not_found", "No se encontró la revisión de oferta.")
    return result


def scoped_rfq_view(rfq):
    visible = {k: rfq[k] for k in ("id", "description", "category", "currency", "deadline", "opened_at",
                                     "state", "publication_version", "lines", "weights")}
    visible["submission_open"] = rfq["state"] == "OPEN" and rfq["deadline"] > datetime.now(UTC)
    return public(visible)


@router.get("/profile", response_model=PortalProfile)
def profile(db: DB, actor: SupplierPrincipal) -> Record:
    item = supplier(db, actor.org_id, actor.supplier_id)
    return public({k: item[k] for k in ("id", "code", "trade_name", "legal_name", "country", "currency", "state", "profile")})


@router.get("/rfqs", response_model=PortalInvitations)
def invitations(db: DB, actor: SupplierPrincipal, limit: Limit = 40, offset: Offset = 0) -> Page:
    return paged(rows(db, """
        SELECT r.id,r.description,r.category,r.currency,r.deadline,r.state,r.publication_version
        FROM rfq_invitations i JOIN rfqs r ON r.org_id=i.org_id AND r.id=i.rfq_id
        WHERE i.org_id=:org AND i.supplier_id=:supplier AND r.opened_at IS NOT NULL
        ORDER BY r.updated_at DESC,r.id LIMIT :limit OFFSET :offset
    """, org=actor.org_id, supplier=actor.supplier_id, limit=limit+1, offset=offset), limit, offset)


@router.get("/rfqs/{rfq_id}", response_model=PortalRfq)
def details(rfq_id: UUID, db: DB, actor: SupplierPrincipal) -> Record:
    return scoped_rfq_view(invited(db, actor, rfq_id))


@router.get("/rfqs/{rfq_id}/quotations", response_model=QuotePage)
def quotations(rfq_id: UUID, db: DB, actor: SupplierPrincipal, limit: Limit = 40, offset: Offset = 0) -> Page:
    invited(db, actor, rfq_id)
    return paged(rows(db, """
        SELECT * FROM quote_revisions WHERE org_id=:org AND rfq_id=:id AND supplier_id=:supplier
        ORDER BY revision DESC LIMIT :limit OFFSET :offset
    """, org=actor.org_id, id=rfq_id, supplier=actor.supplier_id, limit=limit+1, offset=offset), limit, offset)


@router.get("/quotations/{quote_id}", response_model=QuoteView)
def get_quote(quote_id: UUID, db: DB, actor: SupplierPrincipal) -> Record:
    return public(scoped_quote(db, actor, quote_id))


def quote_fields(data: QuoteInput, rfq) -> dict:
    if data.valid_until < datetime.now(UTC).date():
        fail(422, "quotation_expired", "Elegí una vigencia igual o posterior al día UTC actual.")
    lines, total = priced_lines(rfq["lines"], data.lines)
    return {**data.model_dump(exclude={"lines", "version"}), "lines": packed(lines), "total": total}


@router.post("/rfqs/{rfq_id}/quotations", status_code=201, response_model=QuoteView)
def create_quote(rfq_id: UUID, data: QuoteInput, db: DB, actor: SupplierPrincipal) -> Record:
    rfq = invited(db, actor, rfq_id, lock=True)
    require_window(rfq)
    eligible_supplier(db, actor.org_id, actor.supplier_id)
    last = one(db, """
        SELECT id,revision,state FROM quote_revisions WHERE org_id=:org AND rfq_id=:id AND supplier_id=:supplier
        ORDER BY revision DESC LIMIT 1
    """, org=actor.org_id, id=rfq_id, supplier=actor.supplier_id)
    if last and last["state"] == "DRAFT":
        fail(409, "draft_exists", "Ya existe un borrador para editar.")
    id = uuid4()
    result = one(db, """
        INSERT INTO quote_revisions(org_id,id,rfq_id,supplier_id,revision,previous_id,currency,lines,total,lead_days,
            valid_until,terms,comments)
        VALUES (:org,:id,:rfq,:supplier,:revision,:previous,:currency,CAST(:lines AS jsonb),:total,:lead_days,
            :valid_until,:terms,:comments) RETURNING *
    """, org=actor.org_id, id=id, rfq=rfq_id, supplier=actor.supplier_id,
        revision=last["revision"]+1 if last else 1, previous=last["id"] if last else None,
        currency=rfq["currency"], **quote_fields(data, rfq))
    audit(db, actor, "quotation.created", "quotation", id, new="DRAFT", metadata={"rfq_id": rfq_id})
    return public(result)


@router.put("/quotations/{quote_id}", response_model=QuoteView)
def edit_quote(quote_id: UUID, data: QuoteEdit, db: DB, actor: SupplierPrincipal) -> Record:
    before = scoped_quote(db, actor, quote_id)
    rfq = invited(db, actor, before["rfq_id"], lock=True)
    require_window(rfq)
    eligible_supplier(db, actor.org_id, actor.supplier_id)
    current = scoped_quote(db, actor, quote_id)
    checked_version(current["version"], data.version)
    require_state(current["state"], {"DRAFT"})
    record = one(db, """
        UPDATE quote_revisions SET lines=CAST(:lines AS jsonb),total=:total,lead_days=:lead_days,
             valid_until=:valid_until,terms=:terms,comments=:comments,version=version+1
        WHERE org_id=:org AND id=:id AND supplier_id=:supplier RETURNING *
    """, org=actor.org_id, id=quote_id, supplier=actor.supplier_id, **quote_fields(data, rfq))
    audit(db, actor, "quotation.updated", "quotation", quote_id, "DRAFT", "DRAFT")
    return public(record)


@router.post("/quotations/{quote_id}/{action}")
def act_quote(quote_id: UUID, action: Literal["submit", "withdraw"], data: Command,
              db: DB, actor: SupplierPrincipal, idempotency_key: Key) -> Mutation:
    quote = scoped_quote(db, actor, quote_id)
    rfq = invited(db, actor, quote["rfq_id"], lock=True)
    args = idem_args(actor, "quotation." + action, quote_id, idempotency_key, data)
    if cached := replay(db, args):
        return cached
    require_window(rfq)
    quote = scoped_quote(db, actor, quote_id)
    checked_version(quote["version"], data.version)
    require_state(quote["state"], {"DRAFT"} if action == "submit" else {"SUBMITTED", "DRAFT"})
    if action == "submit":
        eligible_supplier(db, actor.org_id, actor.supplier_id)
        if quote["valid_until"] < datetime.now(UTC).date():
            fail(409, "quotation_expired", "La vigencia de la oferta finalizó.")
        superseded = one(db, """
            UPDATE quote_revisions SET state='SUPERSEDED',version=version+1
            WHERE org_id=:org AND rfq_id=:rfq AND supplier_id=:supplier AND state='SUBMITTED' RETURNING id
        """, org=actor.org_id, rfq=rfq["id"], supplier=actor.supplier_id)
        if superseded:
            audit(db, actor, "quotation.superseded", "quotation", superseded["id"], "SUBMITTED", "SUPERSEDED",
                  metadata={"replacement_id": quote_id})
    target = "SUBMITTED" if action == "submit" else "WITHDRAWN"
    updated = one(db, """
        UPDATE quote_revisions SET state=:target,version=version+1,
          submitted_at=CASE WHEN :target='SUBMITTED' THEN clock_timestamp() ELSE submitted_at END
        WHERE org_id=:org AND supplier_id=:supplier AND id=:id RETURNING version
    """, org=actor.org_id, supplier=actor.supplier_id, id=quote_id, target=target)
    audit(db, actor, "quotation." + action, "quotation", quote_id, quote["state"], target,
          metadata={"rfq_id": rfq["id"], "reason": data.reason})
    return save_result(db, args, Mutation(id=quote_id, state=target, version=updated["version"]))
