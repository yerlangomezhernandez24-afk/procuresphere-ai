from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from ..enterprise.auth import APIModel

Perspective = Literal["request", "order", "invoice", "exception", "workflow", "source_to_pay"]
SlaKey = Literal["approval", "rfq_response", "receipt", "exception", "finance"]
ReportKind = Literal["overview", "spend", "budget", "supplier", "process", "sla", "quality", "scenario"]
Category = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
NonnegativeMoney = Annotated[Decimal, Field(ge=0, max_digits=15, decimal_places=2)]
Adjustment = Annotated[Decimal, Field(ge=-100, le=1000, max_digits=6, decimal_places=2)]


class Filters(APIModel):
    start: date
    end: date
    department: UUID | None = None
    supplier: UUID | None = None
    category: Category | None = None
    currency: Currency | None = None
    status: Literal["DRAFT", "SUBMITTED", "UNDER_REVIEW", "APPROVED", "REJECTED", "CANCELLED"] | None = None

    @model_validator(mode="after")
    def period(self):
        if not (date(2000, 1, 1) <= self.start <= self.end < date(2100, 1, 1)) or (self.end - self.start).days >= 366:
            raise ValueError("Usá un período válido de hasta 366 días.")
        return self


class Snapshot(APIModel):
    id: UUID
    org_id: UUID
    created_at: datetime
    schema_version: int
    filters: Filters
    digest: str


class SnapshotDetail(Snapshot):
    counts: dict[str, int]
    sources: dict[str, str]
    warnings: list[str]


class Page[T](APIModel):
    items: list[T]
    next_offset: int | None = None


class Event(APIModel):
    id: str
    activity: str
    occurred_at: datetime
    recorded_at: datetime | None = None
    source: str
    source_id: str
    source_version: int | None = None
    resource_type: str
    resource_id: str
    actor_role: str | None = None
    state: str | None = None
    correlation_id: UUID | None = None
    causation_id: UUID | None = None
    objects: dict[str, str]


class PolicyInput(APIModel):
    key: SlaKey
    version: int = Field(ge=0, strict=True)
    target_minutes: int = Field(ge=1, le=525600, strict=True)


class Policy(APIModel):
    key: SlaKey
    version: int
    target_minutes: int
    created_at: datetime


class ScenarioInput(APIModel):
    snapshot_id: UUID
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    currency: Currency
    budget_id: UUID | None = None
    order_id: UUID | None = None
    hypothetical_cost: NonnegativeMoney | None = None
    price_percent: Adjustment = Decimal(0)
    budget_percent: Adjustment = Decimal(0)
    delay_minutes: int = Field(default=0, ge=0, le=525600, strict=True)
    received_percent: Annotated[Decimal, Field(ge=0, le=100, decimal_places=2)] = Decimal(100)
    supplier_id: UUID | None = None
    supplier_cost: NonnegativeMoney | None = None
    approval_threshold: NonnegativeMoney | None = None
    wait_reduction_minutes: int = Field(default=0, ge=0, le=525600, strict=True)

    @model_validator(mode="after")
    def base(self):
        if (self.order_id is None) == (self.hypothetical_cost is None):
            raise ValueError("Seleccioná una orden o ingresá un costo hipotético.")
        if (self.supplier_id is None) != (self.supplier_cost is None):
            raise ValueError("El proveedor alternativo requiere un costo supuesto.")
        return self


class Scenario(APIModel):
    id: UUID
    snapshot_id: UUID
    created_at: datetime
    parameters: ScenarioInput
    result: dict


class ReportInput(APIModel):
    snapshot_id: UUID
    kind: ReportKind
    format: Literal["csv", "json"]
    scenario_id: UUID | None = None
    perspective: Perspective = "source_to_pay"

    @model_validator(mode="after")
    def scope(self):
        if (self.kind == "scenario") != (self.scenario_id is not None):
            raise ValueError("El informe de escenarios requiere una simulación del snapshot.")
        return self


class Export(APIModel):
    id: UUID
    snapshot_id: UUID
    created_at: datetime
    kind: ReportKind
    format: Literal["csv", "json"]
    digest: str
    size: int


class AnalyticalView(APIModel):
    snapshot_id: UUID
    filters: Filters
    captured_at: datetime
    result: dict
