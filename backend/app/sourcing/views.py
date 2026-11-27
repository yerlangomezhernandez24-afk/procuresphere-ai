from datetime import date, datetime
from typing import Literal
from uuid import UUID

from ..enterprise.auth import APIModel

SupplierState = Literal["DRAFT", "PENDING_REVIEW", "ACTIVE", "SUSPENDED", "BLOCKED", "ARCHIVED"]
RFQState = Literal["DRAFT", "OPEN", "CLOSED", "EVALUATING", "AWARDED", "CANCELLED"]
QuoteState = Literal["DRAFT", "SUBMITTED", "WITHDRAWN", "SUPERSEDED", "SELECTED", "NOT_SELECTED"]
OrderState = Literal["DRAFT", "PENDING_APPROVAL", "APPROVED", "ISSUED", "ACKNOWLEDGED",
                     "PARTIALLY_RECEIVED", "FULLY_RECEIVED", "CLOSED", "CANCELLED"]
Unit = Literal["EACH", "SERVICE", "KG", "HOUR"]


class ContactView(APIModel):
    name: str
    email: str
    phone: str


class EvidenceView(APIModel):
    title: str
    kind: Literal["REGISTRATION", "CAPABILITY", "INSURANCE", "OTHER"]
    reference: str


class ProfileFields(APIModel):
    categories: list[str]
    contacts: list[ContactView]
    documents: list[EvidenceView]
    commercial_terms: str
    delivery_terms: str
    payment_terms: str


class SupplierSummary(APIModel):
    id: UUID
    code: str
    trade_name: str
    legal_name: str
    country: str
    currency: str
    state: SupplierState


class InternalSupplierSummary(SupplierSummary):
    version: int


class SupplierPage(APIModel):
    items: list[InternalSupplierSummary]
    next_offset: int | None


class PortalProfile(SupplierSummary):
    profile: ProfileFields


class SupplierView(PortalProfile):
    org_id: UUID
    version: int
    tax_id: str
    created_by: UUID
    updated_at: datetime


class LineView(APIModel):
    position: int
    description: str
    quantity: str
    unit: Unit
    details: str


class PriceView(LineView):
    unit_cost: str
    discount: str
    tax: str
    extra: str
    base: str
    discount_amount: str
    tax_amount: str
    total: str


class WeightsView(APIModel):
    price: int
    delivery: int
    quality: int


class PortalInvitation(APIModel):
    id: UUID
    description: str
    category: str
    currency: str
    deadline: datetime
    state: RFQState
    publication_version: int | None


class PortalInvitations(APIModel):
    items: list[PortalInvitation]
    next_offset: int | None


class PortalRfq(PortalInvitation):
    opened_at: datetime
    submission_open: bool
    lines: list[LineView]
    weights: WeightsView


class QuoteView(APIModel):
    org_id: UUID
    id: UUID
    rfq_id: UUID
    supplier_id: UUID
    revision: int
    previous_id: UUID | None
    state: QuoteState
    version: int
    currency: str
    lines: list[PriceView]
    total: str
    lead_days: int
    valid_until: date
    terms: str
    comments: str
    submitted_at: datetime | None


class QuotePage(APIModel):
    items: list[QuoteView]
    next_offset: int | None


class QuoteComponent(APIModel):
    criterion: Literal["price", "delivery", "quality"]
    value: str | int | None
    normalized: str
    weight: int
    contribution: str
    evidence: str


class ComparedOffer(APIModel):
    id: UUID
    supplier_id: UUID
    revision: int
    state: QuoteState
    currency: str
    total: str
    lead_days: int
    valid_until: date
    terms: str
    comments: str
    lines: list[PriceView]
    supplier: str
    supplier_state: SupplierState
    exclusions: list[str]
    components: list[QuoteComponent]
    score: str | None


class ComparisonView(APIModel):
    method: Literal["relative-min-v1"]
    publication_version: int
    currency: str
    weights: WeightsView
    offers: list[ComparedOffer]


class OrderSummary(APIModel):
    id: UUID
    number: int
    supplier_id: UUID
    currency: str
    total: str
    expected_on: date
    issued_at: datetime | None
    state: OrderState
    version: int


class OrderListRow(OrderSummary):
    supplier: str


class OrderPage(APIModel):
    items: list[OrderListRow]
    next_offset: int | None


class PortalOrder(OrderSummary):
    terms: str


class OrderLine(APIModel):
    position: int
    description: str
    quantity: str
    unit: Unit
    pricing: PriceView
    total: str
    accepted: str
    rejected: str
    cancelled: str
    pending: str


class ReceiptSummary(APIModel):
    id: UUID
    delivery_reference: str
    received_at: datetime


class PortalOrderDetail(APIModel):
    order: PortalOrder
    lines: list[OrderLine]
    receipts: list[ReceiptSummary]


class RFQSummary(APIModel):
    id: UUID
    description: str
    category: str
    currency: str
    state: RFQState
    deadline: datetime
    version: int
    request_number: int


class RFQPage(APIModel):
    items: list[RFQSummary]
    next_offset: int | None


class InternalRFQ(RFQSummary):
    org_id: UUID
    req_id: UUID
    owner_id: UUID
    opened_at: datetime | None
    publication_version: int | None
    lines: list[LineView]
    weights: WeightsView
    updated_at: datetime


class InvitationName(APIModel):
    id: UUID
    trade_name: str
    state: SupplierState


class AwardView(APIModel):
    org_id: UUID
    id: UUID
    rfq_id: UUID
    supplier_id: UUID
    quote_id: UUID
    proposed_by: UUID
    confirmed_by: UUID | None
    justification: str
    evaluation: ComparisonView
    state: Literal['PROPOSED', 'CONFIRMED', 'REJECTED']
    created_at: datetime
    confirmed_at: datetime | None


class WorkspaceView(APIModel):
    rfq: InternalRFQ
    invitations: list[InvitationName]
    award: AwardView | None


class InternalOrder(PortalOrder):
    supplier: str
    org_id: UUID
    award_id: UUID
    req_id: UUID
    rfq_id: UUID
    quote_id: UUID
    reservation_id: UUID
    budget_id: UUID
    cost_center_id: UUID
    prepared_by: UUID
    approved_by: UUID | None
    issued_by: UUID | None
    updated_at: datetime


class CommitmentView(APIModel):
    budget_id: UUID
    original: str
    held: str
    currency: str


class OrderEvent(APIModel):
    action: str
    actor: str
    previous_state: str | None
    new_state: str | None
    occurred_at: datetime
    correlation_id: UUID
    metadata: dict


class OrderDetail(APIModel):
    order: InternalOrder
    lines: list[OrderLine]
    receipts: list[ReceiptSummary]
    commitment: CommitmentView | None
    history: list[OrderEvent]


class ReceiptHeader(ReceiptSummary):
    order_id: UUID
    receiver: str
    notes: str


class ReceiptLineView(APIModel):
    position: int
    description: str
    unit: Unit
    delivered: str
    accepted: str
    rejected: str
    notes: str


class ReceiptDetail(APIModel):
    receipt: ReceiptHeader
    lines: list[ReceiptLineView]


class ProcurementDashboard(APIModel):
    active_suppliers: int
    supplier_reviews: int
    open_rfqs: int
    due_rfqs: int
    pending_awards: int
    open_orders: int
    partial_orders: int
    fulfilled_orders: int
    submitted_revisions: int
