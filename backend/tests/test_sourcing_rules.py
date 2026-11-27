from decimal import Decimal

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.sourcing.common import require_state
from app.sourcing.portal import PriceInput, priced_lines
from app.sourcing.receiving import ReceiptLine
from app.sourcing.rfqs import Weights, make_lines


def test_offer_rounds_base_discount_tax_then_total():
    lines = [{"position": 1, "description": "Servicio", "quantity": "1.005", "unit": "HOUR", "details": ""}]
    prices = [PriceInput(position=1, unit_cost=Decimal("1.00"), discount=Decimal("50.00"),
                         extra=Decimal("0.05"), tax=Decimal("10.00"))]
    breakdown, total = priced_lines(lines, prices)
    item = breakdown[0]
    assert (item["base"], item["discount_amount"], item["tax_amount"], total) == (
        Decimal("1.01"), Decimal("0.51"), Decimal("0.06"), Decimal("0.61"))


def test_price_requires_position_coverage():
    price = PriceInput(position=2, unit_cost=Decimal("1.00"))
    with pytest.raises(HTTPException) as failure:
        priced_lines([{"position": 1}], [price])
    assert failure.value.detail["code"] == "incompatible_quotation"


def test_weights_require_one_hundred_percent():
    assert Weights(price=40, delivery=35, quality=25).model_dump() == {"price": 40, "delivery": 35, "quality": 25}
    with pytest.raises(ValidationError, match="deben sumar 100"):
        Weights(price=40, delivery=35, quality=15)


def test_receipt_rejects_unbalanced_quantity_and_missing_reason():
    with pytest.raises(ValidationError, match="suma aceptada y rechazada"):
        ReceiptLine(position=1, delivered=Decimal(3), accepted=Decimal(1), rejected=Decimal(1))
    with pytest.raises(ValidationError, match="requiere una observación"):
        ReceiptLine(position=1, delivered=Decimal(2), accepted=Decimal(1), rejected=Decimal(1))


def test_unit_and_state_guards():
    with pytest.raises(HTTPException) as invalid_unit:
        make_lines([{"position": 1, "quantity": "0.125", "description": "Servicio divisible"}], [])
    assert invalid_unit.value.detail["code"] == "fractional_unit"
    require_state("APPROVED", {"APPROVED"})
    with pytest.raises(HTTPException) as outdated:
        require_state("DRAFT", {"APPROVED"})
    assert outdated.value.status_code == 409 and outdated.value.detail["code"] == "invalid_state_transition"
