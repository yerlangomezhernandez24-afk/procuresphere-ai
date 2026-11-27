from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Generic, Literal, TypeVar
from uuid import UUID

from pydantic import BeforeValidator, Field, model_validator

from ..enterprise.auth import APIModel
from ..enterprise.contracts import Amount, Currency, Quantity, Reason, UnitCost, Version
from ..sourcing.common import Label, Notes

Kind = Literal["INVOICE", "ORDER", "RECEIPT", "QUOTATION", "EXCEPTION", "COMMERCIAL"]
DocState = Literal["RECEIVED", "EXTRACTED", "REVIEW_REQUIRED", "VERIFIED", "UNSUPPORTED", "FAILED"]
InvoiceState = Literal["DRAFT", "VALIDATED", "EXCEPTION_REQUIRED", "REVIEW_PENDING", "SIMULATED_READY",
                       "REJECTED", "RETURNED_FOR_CORRECTION"]
MatchState = Literal["MATCHED", "MATCHED_WITH_TOLERANCE", "PARTIAL_MATCH", "EXCEPTION_REQUIRED", "BLOCKED"]
CaseState = Literal["OPEN", "ASSIGNED", "UNDER_REVIEW", "WAITING_FOR_INFORMATION", "RESOLVED"]
DecisionState = Literal["APPROVED_FOR_SIMULATION", "REJECTED", "RETURNED_FOR_CORRECTION"]
Unit = Literal["EACH", "SERVICE", "KG", "HOUR"]
def exact_decimal(value):
    if isinstance(value, float) or isinstance(value, bool):
        raise ValueError("Usá una cadena decimal o un entero para estos valores.")
    return value


ExactQuantity = Annotated[Quantity, BeforeValidator(exact_decimal)]
ExactUnitCost = Annotated[UnitCost, BeforeValidator(exact_decimal)]
ExactAmount = Annotated[Amount, BeforeValidator(exact_decimal)]
Rate = Annotated[Decimal, BeforeValidator(exact_decimal),
                 Field(ge=0, le=100, max_digits=5, decimal_places=2, allow_inf_nan=False)]
Tolerance = Annotated[Decimal, BeforeValidator(exact_decimal), Field(ge=0, le=1000, max_digits=6, decimal_places=2, allow_inf_nan=False)]
Position = Annotated[int, Field(ge=1, le=50)]
T = TypeVar("T")


class Page(APIModel, Generic[T]):
    items: list[T]
    next_offset: int | None


class DocumentInput(APIModel):
    supplier_id: UUID | None = None
    kind: Kind = "INVOICE"
    related_id: UUID | None = None
    supersedes_id: UUID | None = None
    name: Label


class DocumentView(APIModel):
    id: UUID
    supplier_id: UUID | None
    kind: Kind
    related_id: UUID | None
    supersedes_id: UUID | None
    original_name: str
    mime: str
    size: int
    sha256: str
    status: DocState
    version: int
    created_at: datetime


class ExtractedField(APIModel):
    field: str
    original: str
    normalized: str
    page: int | None = None
    fragment: str
    method: str


class ExtractionResult(APIModel):
    fields: list[ExtractedField] = Field(default_factory=list)
    payload: dict = Field(default_factory=dict)
    pages: list[str] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)


class ExtractionView(APIModel):
    document_version: int
    status: DocState
    method: str
    result: ExtractionResult
    created_at: datetime


class InvoiceLineInput(APIModel):
    item_code: Label
    description: Label
    unit: Unit
    quantity: ExactQuantity
    unit_cost: ExactUnitCost
    discount_rate: Rate = Decimal(0)
    tax_rate: Rate = Decimal(0)
    order_position: Position | None = None
    extra: Annotated[Decimal, BeforeValidator(exact_decimal), Field(ge=0,max_digits=14,decimal_places=2,allow_inf_nan=False)] = Decimal(0)

    @model_validator(mode="after")
    def indivisible(self):
        if self.unit == "EACH" and self.quantity != self.quantity.to_integral_value():
            raise ValueError("Una unidad indivisible requiere una cantidad entera.")
        return self


class InvoiceInput(APIModel):
    order_id: UUID
    invoice_number: Label
    fiscal_key: Label | None = None
    issued_on: date
    due_on: date
    currency: Currency
    terms: Notes = ""
    document_id: UUID | None = None
    reported_total: ExactAmount
    lines: list[InvoiceLineInput] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def coherent(self):
        if self.due_on < self.issued_on:
            raise ValueError("El vencimiento antecede a la emisión.")
        positions = [line.order_position for line in self.lines if line.order_position is not None]
        if len(set(positions)) != len(positions):
            raise ValueError("Cada posición de orden puede aparecer una vez por factura.")
        return self


class InvoiceEdit(InvoiceInput):
    version: Version
    reason: Reason


class InvoiceLineView(InvoiceLineInput):
    position: int
    base: Decimal
    discount: Decimal
    net: Decimal
    tax: Decimal
    total: Decimal


class InvoiceView(APIModel):
    id: UUID
    order_id: UUID
    order_number: int
    supplier_id: UUID
    supplier: str
    invoice_number: str
    fiscal_key: str | None
    issued_on: date
    due_on: date
    currency: str
    terms: str
    document_id: UUID | None
    reported_total: Decimal
    subtotal: Decimal
    discount: Decimal
    tax: Decimal
    total: Decimal
    status: InvoiceState
    version: int
    content_version: int
    current_run_id: UUID | None
    created_at: datetime


class PolicyInput(APIModel):
    absolute: Tolerance
    percentage: Rate
    unit_price: Tolerance
    rounding: Annotated[Decimal, BeforeValidator(exact_decimal), Field(ge=0, le=Decimal("0.05"), decimal_places=2, allow_inf_nan=False)]
    reason: Reason


class PolicyView(APIModel):
    version: int
    absolute: Decimal
    percentage: Decimal
    unit_price: Decimal
    rounding: Decimal


class Difference(APIModel):
    code: str
    position: int = 0
    actual: str | None = None
    expected: str | None = None


class MatchedLine(APIModel):
    position: int
    order_position: int | None
    ordered: Decimal
    received: Decimal
    previously_invoiced: Decimal
    available: Decimal
    invoiced: Decimal
    unit: str
    expected_total: Decimal | None
    invoice_total: Decimal
    expected_unit_cost: Decimal | None
    invoice_unit_cost: Decimal
    receipt_ids: list[UUID]


class MatchEvidence(APIModel):
    engine: str
    order_id: UUID
    document_id: UUID | None
    document_version: int | None
    policy: PolicyView
    lines: list[MatchedLine]
    issues: list[Difference]
    tolerated: list[Difference]


class MatchView(APIModel):
    id: UUID
    invoice_revision: int
    order_version: int
    policy_version: int
    status: MatchState
    result: MatchEvidence
    correlation_id: UUID
    created_at: datetime


class CaseView(APIModel):
    id: UUID
    invoice_id: UUID
    invoice_number: str
    code: str
    invoice_position: int
    candidate_id: UUID | None
    severity: str
    state: CaseState
    owner_id: UUID | None
    owner: str | None
    evidence: dict
    version: int
    updated_at: datetime


class CaseCommand(APIModel):
    version: Version
    action: Literal["assign", "review", "request_information", "comment", "resolve", "reopen"]
    reason: Reason
    owner_id: UUID | None = None
    evidence_id: UUID | None = None
    duplicate_confirmed: bool = False


class DecisionInput(APIModel):
    version: Version
    decision: DecisionState
    reason: Reason


class DecisionView(APIModel):
    id: UUID
    match_id: UUID
    decision: DecisionState
    reason: str
    actor: str
    correlation_id: UUID
    created_at: datetime


class Activity(APIModel):
    id: UUID
    action: str
    actor: str
    metadata: dict
    correlation_id: UUID
    occurred_at: datetime


class InvoiceDetail(APIModel):
    invoice: InvoiceView
    lines: list[InvoiceLineView]
    document: DocumentView | None
    current_match: MatchView | None
    stale: bool
    exceptions: list[CaseView]
    decisions: list[DecisionView]
    activity: list[Activity]


class ApDashboard(APIModel):
    received: int
    pending: int
    matched: int
    blocked: int
    simulated: int
    exceptions: int
    by_currency: list[dict[str, str | int]]
    aging: list[dict[str, str | int]]
