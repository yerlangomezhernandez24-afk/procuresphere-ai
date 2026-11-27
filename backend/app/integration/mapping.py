"""Declarative field mappings between the order snapshot and the ERP contract."""
from datetime import date
from decimal import Decimal, InvalidOperation

from ..sourcing.common import money
from .contracts import ExternalOrder, Mapping, Rule

DEFAULT = Mapping(fields={
    "reference": Rule(source="id"), "number": Rule(source="number", operator="text"),
    "currency_code": Rule(source="currency", operator="upper"), "value": Rule(source="total", operator="money"),
    "delivery_day": Rule(source="expected_on", operator="date"), "vendor_ref": Rule(source="supplier_id"),
    "items": Rule(source="lines"),
})
EXAMPLE = {
    "id": "407ae40d-21aa-47c7-b7f8-b19d76dac775", "number": 101,
    "currency": "USD", "total": "3000.00", "expected_on": "2026-12-10",
    "supplier_id": "d1475981-5dba-4bde-85a9-a9ffd344bbd8",
    "lines": [{"position": 1, "quantity": "30.000", "unit": "EACH", "total": "3000.00"}],
}


def transform(payload, mapping: Mapping) -> ExternalOrder:
    output = {}
    for target, rule in mapping.fields.items():
        value = payload[rule.source]
        if rule.operator != "copy" and not isinstance(value, (str, int)):
            raise ValueError("La operación solo admite valores escalares.")
        if rule.operator == "text":
            value = str(value)
        elif rule.operator == "upper":
            value = str(value).upper()
        elif rule.operator == "money":
            try:
                value = str(money(Decimal(value)))
            except InvalidOperation as exc:
                raise ValueError("Importe inválido en el mapa.") from exc
        elif rule.operator == "date":
            value = date.fromisoformat(str(value)).isoformat()
        elif rule.operator == "enum":
            if value not in rule.values:
                raise ValueError("Valor sin equivalencia de enumeración.")
            value = rule.values[value]
        output[target] = value
    order = ExternalOrder.model_validate(output)
    # A map may normalize representation, but must preserve the financial and resource identity.
    original = DEFAULT.fields
    if any(mapping.fields[target].source != original[target].source for target in original):
        raise ValueError("El contrato ERP v1 conserva la fuente autorizada de cada campo.")
    if order.currency_code != payload["currency"].upper() or Decimal(order.value) != Decimal(payload["total"]):
        raise ValueError("El mapa debe conservar la moneda y el importe oficial.")
    return order
