from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from .auth import APIModel, Email, Name, Password

Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Version = Annotated[int, Field(strict=True, ge=1, lt=2_147_483_647)]
Amount = Annotated[Decimal, Field(gt=0, max_digits=19, decimal_places=2, allow_inf_nan=False)]
Quantity = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=3, allow_inf_nan=False)]
UnitCost = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2, allow_inf_nan=False)]
Priority = Literal["LOW", "NORMAL", "HIGH", "URGENT"]
Status = Literal["DRAFT", "SUBMITTED", "UNDER_REVIEW", "APPROVED", "REJECTED", "CANCELLED"]
Role = Literal["org_admin", "requester", "approver", "budget_manager", "procurement_officer", "auditor",
               "receiving_officer", "payables_analyst", "financial_approver"]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
RoleList = Annotated[set[Role], Field(min_length=1, max_length=9)]
CENT = Decimal("0.01")
MAX_TOTAL = Decimal("99999999999999999.99")


class Named(APIModel):
    id: UUID
    name: str


class CostCenterView(Named):
    department_id: UUID
    code: str


class NewMember(APIModel):
    email: Email
    name: Name
    password: Password
    roles: RoleList
    department_id: UUID | None = None


class MemberChange(APIModel):
    roles: RoleList
    department_id: UUID | None = None
    active: bool


class MemberView(APIModel):
    id: UUID
    email: str
    name: str
    roles: list[Role]
    department_id: UUID | None
    active: bool


class LineInput(APIModel):
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)]
    quantity: Quantity
    unit_cost: UnitCost

    @property
    def total(self) -> Decimal:
        return (self.quantity * self.unit_cost).quantize(CENT, rounding=ROUND_HALF_UP)


class LineView(APIModel):
    position: int
    description: str
    quantity: Decimal
    unit_cost: Decimal
    total: Decimal


class ReqInput(APIModel):
    department_id: UUID
    cost_center_id: UUID
    justification: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    priority: Priority = "NORMAL"
    needed_on: date
    currency: Currency
    lines: Annotated[list[LineInput], Field(min_length=1, max_length=50)]

    @property
    def total(self) -> Decimal:
        return sum((line.total for line in self.lines), Decimal(0))

    @model_validator(mode="after")
    def validate_total(self):
        if self.total > MAX_TOTAL or any(line.total <= 0 for line in self.lines):
            raise ValueError("Los importes redondeados deben ser positivos y estar dentro del rango.")
        return self


class ReqUpdate(ReqInput):
    version: Version


class Transition(APIModel):
    version: Version
    reason: Reason | None = None


class Rejection(Transition):
    reason: Reason


class ReqSummary(APIModel):
    id: UUID
    number: int
    requester_id: UUID
    requester: str
    department_id: UUID
    department: str
    cost_center_id: UUID
    cost_center: str
    priority: Priority
    needed_on: date
    currency: Currency
    total: Decimal
    status: Status
    version: int
    created_at: datetime
    updated_at: datetime


class ReqPage(APIModel):
    items: list[ReqSummary]
    next_offset: int | None


class BudgetView(APIModel):
    id: UUID
    cost_center_id: UUID
    cost_center: str
    currency: str
    starts_on: date
    ends_on: date
    allocated: Decimal
    reserved: Decimal
    committed: Decimal
    available: Decimal
    active: bool
    version: int


class DecisionView(APIModel):
    actor_id: UUID
    actor: str
    decision: Literal["APPROVED", "REJECTED"]
    reason: str | None
    previous_status: str
    occurred_at: datetime


class ReservationView(APIModel):
    id: UUID
    requisition_id: UUID
    budget_id: UUID
    currency: str
    amount: Decimal
    created_at: datetime
    state: Literal['PENDING', 'CONVERTED']


class ReqDetail(ReqSummary):
    justification: str
    lines: list[LineView]
    budget: BudgetView | None
    reservation: ReservationView | None
    decisions: list[DecisionView]


class TransitionResult(APIModel):
    id: UUID
    status: Status
    version: int
    reservation_id: UUID | None = None


class BudgetInput(APIModel):
    cost_center_id: UUID
    currency: Currency
    starts_on: date
    ends_on: date
    allocated: Amount

    @model_validator(mode="after")
    def valid_period(self):
        if self.ends_on < self.starts_on:
            raise ValueError("El período presupuestario está invertido.")
        return self


class BudgetUpdate(APIModel):
    allocated: Amount
    active: bool
    version: Version


class BudgetPage(APIModel):
    items: list[BudgetView]
    next_offset: int | None


class AuditView(APIModel):
    id: UUID
    org_id: UUID
    actor_id: UUID
    actor: str
    action: str
    resource: str
    resource_id: UUID
    correlation_id: UUID
    previous_state: str | None
    new_state: str | None
    outcome: str
    actor_kind: str
    metadata: dict
    occurred_at: datetime


class AuditPage(APIModel):
    items: list[AuditView]
    next_offset: int | None


class BudgetTotal(APIModel):
    currency: str
    allocated: Decimal
    reserved: Decimal
    committed: Decimal
    available: Decimal


class Dashboard(APIModel):
    pending: int
    approved: int
    rejected: int
    budget: list[BudgetTotal]
    activity: list[AuditView]

