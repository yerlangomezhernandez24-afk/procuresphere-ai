import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.payables.models import InvoiceLineInput
from app.payables.parsers import parse_document

CORPUS = Path(__file__).with_name("fixtures") / "phase3"
MIME = {".pdf": "application/pdf", ".xml": "application/xml", ".json": "application/json"}


def flatten(data, prefix=""):
    if isinstance(data, list):
        for index, value in enumerate(data, 1):
            yield from flatten(value, f"{prefix}.{index}")
    elif isinstance(data, dict):
        for field, value in data.items():
            yield from flatten(value, f"{prefix}.{field}" if prefix else field)
    else:
        yield prefix, data


def evaluate():
    manifest = json.loads((CORPUS / "expected.json").read_text(encoding="utf-8"))
    counts = dict(documents=len(manifest), expected_fields=0, correct=0, incorrect=0,
                  unrecovered=0, rejected=0, needs_review=0, unsupported=0)
    details = []
    for name, expected in manifest.items():
        file = CORPUS / name
        state, _, result = parse_document(MIME[file.suffix], file.read_bytes())
        assert state == expected["state"], (name, state, result.issues)
        found = dict(flatten(result.payload))
        correct = wrong = absent = 0
        for path, target in flatten(expected["fields"]):
            if path not in found:
                absent += 1
            elif found[path] == target:
                correct += 1
            else:
                wrong += 1
        counts["expected_fields"] += correct + wrong + absent
        counts["correct"] += correct
        counts["incorrect"] += wrong
        counts["unrecovered"] += absent
        counts["rejected"] += state == "FAILED"
        counts["needs_review"] += state in {"EXTRACTED", "REVIEW_REQUIRED", "UNSUPPORTED"}
        counts["unsupported"] += state == "UNSUPPORTED"
        details.append({"file": name, "status": state, "correct": correct, "incorrect": wrong,
                        "unrecovered": absent, "issues": result.issues})
    return {"counts": counts, "details": details}


def test_controlled_document_corpus():
    report = evaluate()
    counts = report["counts"]
    assert counts["documents"] == 9 and counts["rejected"] == 2 and counts["unsupported"] == 1
    assert counts["incorrect"] == 0 and counts["unrecovered"] == 1
    conflict = next(item for item in report["details"] if item["file"] == "conflicting-total.pdf")
    assert conflict["issues"] == ["conflicting:reported_total"]


def test_contract_rejects_binary_float():
    with pytest.raises(ValidationError, match="cadena decimal"):
        InvoiceLineInput(item_code="SKU", description="Prueba", unit="KG", quantity=0.1, unit_cost="2.10")


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
