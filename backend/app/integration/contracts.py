"""Versioned and closed wire contracts for the local ERP adapter."""
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, StringConstraints, model_validator

from ..enterprise.auth import APIModel

ORDER = "purchase.order.issued"
EVENT_TYPES = (
    "purchase.request.approved", "procurement.rfq.published", "procurement.award.confirmed",
    ORDER, "purchase.order.cancelled", "procurement.receipt.recorded",
    "finance.invoice.received", "finance.reconciliation.completed", "finance.exception.opened",
    "finance.exception.resolved", "finance.decision.recorded", "workflow.execution.completed",
)
MAX_BODY = 65536
Money = Annotated[str, StringConstraints(pattern=r"^\d{1,17}\.\d{2}$", max_length=20)]
Quantity = Annotated[str, StringConstraints(pattern=r"^\d{1,9}(\.\d{1,3})?$", max_length=14)]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$", min_length=3, max_length=3)]
Code = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9_]{1,40}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=250)]


class OrderLine(APIModel):
    position: int = Field(ge=1, le=50, strict=True)
    quantity: Quantity
    unit: Code
    total: Money


class ExternalOrder(APIModel):
    reference: UUID
    number: Annotated[str, StringConstraints(min_length=1, max_length=40)]
    currency_code: Currency
    value: Money
    delivery_day: date
    vendor_ref: UUID
    items: list[OrderLine] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def check_totals(self):
        if len({item.position for item in self.items}) != len(self.items) or any(Decimal(item.quantity) <= 0 for item in self.items):
            raise ValueError("Las líneas deben tener posiciones únicas y cantidades positivas.")
        if sum(Decimal(item.total) for item in self.items) != Decimal(self.value):
            raise ValueError("El importe requiere coincidir con la suma de líneas.")
        return self


class StatusData(APIModel):
    state: Code | None
    receipt_id: UUID | None = None


class EventMessage(APIModel):
    id: UUID
    event_id: UUID
    event_type: str
    contract_version: Literal[1]
    organization: UUID
    connector: UUID
    resource_type: str = Field(min_length=1, max_length=40)
    resource_id: UUID
    occurred_at: AwareDatetime
    correlation_id: UUID
    causation_id: UUID | None = None
    source: Literal["audit_events", "automation_activity"]
    source_id: str = Field(min_length=1, max_length=40)
    mapping_version: int = Field(ge=1)
    payload: ExternalOrder | StatusData

    @model_validator(mode="after")
    def compatible(self):
        if self.event_type not in EVENT_TYPES or (self.event_type == ORDER) != isinstance(self.payload, ExternalOrder):
            raise ValueError("El tipo de evento y su carga deben coincidir.")
        if self.event_type == ORDER and self.payload.reference != self.resource_id:
            raise ValueError("La referencia de la orden debe coincidir con el recurso.")
        return self


class ReceiptLine(APIModel):
    position: int = Field(ge=1, le=50, strict=True)
    delivered: Quantity
    accepted: Quantity
    rejected: Quantity
    reason: Annotated[str, StringConstraints(max_length=100)] = ""

    @model_validator(mode="after")
    def balanced(self):
        if Decimal(self.delivered) <= 0 or Decimal(self.accepted) + Decimal(self.rejected) != Decimal(self.delivered):
            raise ValueError("La entrega debe ser positiva y cuadrar con la aceptación y el rechazo.")
        if Decimal(self.rejected) and not self.reason.strip():
            raise ValueError("El rechazo requiere un motivo.")
        return self


class ReceiptMessage(APIModel):
    id: UUID
    order_id: UUID
    correlation_id: UUID
    contract_version: Literal[1]
    occurred_at: AwareDatetime
    reference: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,69}$")]
    lines: list[ReceiptLine] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def unique(self):
        if len({line.position for line in self.lines}) != len(self.lines):
            raise ValueError("Las líneas de recepción deben ser únicas.")
        return self


class ReceiptFile(APIModel):
    connector_id: UUID
    rows: list[ReceiptMessage] = Field(min_length=1, max_length=20)


class ConnectorInput(APIModel):
    name: Name
    subscribed: list[str] = Field(default_factory=lambda: [ORDER], min_length=1, max_length=len(EVENT_TYPES))
    allow_receipts: bool = True
    max_attempts: int = Field(default=4, ge=1, le=8, strict=True)

    @model_validator(mode="after")
    def events(self):
        if len(set(self.subscribed)) != len(self.subscribed) or set(self.subscribed) - set(EVENT_TYPES):
            raise ValueError("Seleccioná contratos de salida registrados y únicos.")
        return self


class ConnectorCommand(APIModel):
    revision: int = Field(ge=1, strict=True)
    action: Literal["activate", "pause", "archive", "rotate", "revoke", "test"]


class Review(APIModel):
    action: Literal["apply", "reject"]
    reason: Reason


class Retry(APIModel):
    action: Literal["retry", "acknowledge"]
    reason: Reason


class Rule(APIModel):
    source: Literal["id", "number", "currency", "total", "expected_on", "supplier_id", "lines"]
    operator: Literal["copy", "text", "upper", "money", "date", "enum"] = "copy"
    values: dict[Code, Code] = Field(default_factory=dict, max_length=12)

    @model_validator(mode="after")
    def operators(self):
        if (self.operator == "enum") != bool(self.values):
            raise ValueError("La tabla de valores corresponde a una operación de enumeración.")
        return self


class Mapping(APIModel):
    fields: dict[str, Rule] = Field(min_length=7, max_length=7)

    @model_validator(mode="after")
    def required(self):
        if self.fields.keys() != ExternalOrder.model_fields.keys():
            raise ValueError("El mapa debe cubrir todos los campos del contrato de destino.")
        return self


class MappingCommand(Mapping):
    revision: int = Field(ge=1, strict=True)


class Ack(APIModel):
    id: UUID
    organization: UUID
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    status: Literal["ACCEPTED"]
    recorded_at: AwareDatetime


def schema_registry():
    return [
        {"name": "procure.event", "version": 1, "direction": "outbound", "state": "ACTIVE",
         "compatibility": "exact-version", "events": EVENT_TYPES, "schema": EventMessage.model_json_schema()},
        {"name": "erp.order", "version": 1, "direction": "outbound", "state": "ACTIVE",
         "compatibility": "exact-version", "schema": ExternalOrder.model_json_schema()},
        {"name": "erp.receipt", "version": 1, "direction": "inbound", "state": "ACTIVE",
         "compatibility": "exact-version", "schema": ReceiptMessage.model_json_schema()},
    ]
