"""What-if calculations, rule-based observations and safe exports."""
import csv
import io
import re
from decimal import Decimal

from ..enterprise.core import fail
from ..sourcing.common import money, packed, public
from .metrics import finance
from .process import instant

D100 = Decimal(100)
MAX_EXPORT_BYTES = 4194304


def simulation(data, inputs):
    by_order = {row["id"]: row for row in data["orders"]}
    order = by_order.get(str(inputs.order_id))
    if inputs.order_id and (not order or order["currency"] != inputs.currency or order["state"] == "CANCELLED"):
        fail(404, "analytics_order_not_found", "La orden compatible no está disponible en el snapshot.")
    if inputs.supplier_id and not any(row["id"] == str(inputs.supplier_id) and row["state"] == "ACTIVE"
                                      for row in data["suppliers"]):
        fail(404, "analytics_supplier_not_found", "El proveedor alternativo no está disponible en el snapshot.")
    budget_id = str(inputs.budget_id) if inputs.budget_id else (order["budget_id"] if order else None)
    if order and inputs.budget_id and budget_id != order["budget_id"]:
        fail(422, "analytics_budget_scope", "La orden pertenece a otro presupuesto.")
    budgets = [row for row in data["budgets"] if row["active"] and row["currency"] == inputs.currency
               and (not budget_id or row["id"] == budget_id)]
    if not budgets:
        fail(404, "analytics_budget_not_found", "No hay presupuesto activo en el ámbito y la moneda indicados.")
    original = Decimal(order["total"]) if order else inputs.hypothetical_cost
    balance = sum(Decimal(row["available"]) for row in budgets)
    allocated = sum(Decimal(row["allocated"]) for row in budgets)
    commitment = Decimal(order["held"] or "0") if order else Decimal(0)
    change_in_budget = money(allocated * inputs.budget_percent / D100)
    alternative = money((inputs.supplier_cost if inputs.supplier_cost is not None else original)
                        * (1 + inputs.price_percent / D100))
    available_baseline = money(balance - (original-commitment))
    available_alternative = money(balance + change_in_budget - (alternative-commitment))
    return public({
        "algorithm": "what-if-decimal-v1", "currency": inputs.currency, "baseline_cost": original,
        "alternative_cost": alternative, "cost_delta": alternative-original,
        "cost_delta_percent": money((alternative-original) * D100 / original) if original else None,
        "snapshot_available": balance, "baseline_available": available_baseline,
        "alternative_available": available_alternative, "available_delta": available_alternative-available_baseline,
        "budget_change": change_in_budget, "current_order_commitment": commitment,
        "hypothetical_commitment": alternative, "needs_review": (
            alternative >= inputs.approval_threshold if inputs.approval_threshold is not None else None),
        "remaining_delivery_percent": D100-inputs.received_percent,
        "net_wait_minutes": inputs.delay_minutes-inputs.wait_reduction_minutes,
        "affected_orders": [order["id"]] if order else [],
        "budget_ids": [row["id"] for row in budgets],
        "assumptions": ["El presupuesto se modifica sobre el autorizado. El compromiso existente se descuenta una sola vez.",
                        "La recepción parcial y el tiempo son supuestos independientes del costo.",
                        "El proveedor alternativo usa el costo supuesto del usuario."],
        "warnings": ["El saldo hipotético es negativo."] if available_alternative < 0 else [],
    })


def conformance(population, perspective):
    rules = {
        "request": ("requisition.approve", "order.issue"),
        "source_to_pay": ("requisition.approve", "order.issue"),
        "order": ("order.issue", "receipt.complete"),
        "invoice": ("ap.invoice.validate", "ap.invoice.match"),
        "exception": ("ap.exception.detect", "ap.exception.resolve"),
        "workflow": ("execution.queued", "execution.completed"),
    }
    required, next_step = rules[perspective]
    findings = []
    for case in population:
        timeline = {activity: [item for item in case["events"] if item["activity"] == activity]
                    for activity in (required, next_step)}
        start, end = timeline[required], timeline[next_step]
        if perspective == "order" and not end:
            end = [item for item in case["events"] if item["activity"] in {"receipt.partial", "receipt.recorded"}]
        if perspective == "exception" and not end:
            end = [item for item in case["events"] if item["activity"] == "ap.exception.reconciled"]
        state = "CONFORMS"
        if not case["events"] or (end and not start):
            state = "INSUFFICIENT_DATA"
        elif start and end and instant(end[0]["occurred_at"]) < instant(start[0]["occurred_at"]):
            state = "BREACH"
        elif start and end and end[0]["occurred_at"] == start[0]["occurred_at"]:
            state = "INSUFFICIENT_DATA"
        elif not case["complete"]:
            state = "INCOMPLETE"
        elif not end:
            if case["state"] in {"REJECTED", "CANCELLED", "FAILED"}:
                state = "NOT_APPLICABLE"
            else:
                state = "REFERENCE_DIFFERENCE"
        findings.append({"case_id": case["id"], "state": state, "rule": f"{required} antes de {next_step}",
                         "events": [item["id"] for item in [*start[:1], *end[:1]]]})
    return findings


def recommendations(data, graph, captured, snapshot_id):
    result = []
    financial = finance(data)
    categories = {(row["currency"], row["category"]): Decimal(row["total"]) for row in financial["category"]}

    def add(rule, metric, threshold, value, resources):
        result.append({"rule": rule, "metric": metric, "threshold": threshold, "value": value, "resources": resources,
                       "snapshot_id": snapshot_id, "limits": "Señal para revisión humana. Sin inferencia causal ni cambios automáticos."})

    for row in financial["supplier"]:
        total = categories[(row["currency"], row["category"])]
        share = Decimal(row["total"]) / total if total else Decimal(0)
        if share >= Decimal("0.60"):
            resources = [item["id"] for item in financial["orders"] if item["supplier"] == row["supplier"]
                         and item["category"] == row["category"] and item["currency"] == row["currency"]][:25]
            add("Revisar concentración por categoría", "participación de proveedor", "≥ 60 %",
                str(money(share * D100)) + " %", resources)
    for row in financial["budget_rows"]:
        if Decimal(row["available"]) < Decimal(row["allocated"]) * Decimal("0.10"):
            add("Revisar disponibilidad", "saldo presupuestario relativo", "< 10 %", row["available"], [row["id"]])
    for row in data["exceptions"]:
        age = (instant(captured) - instant(row["created_at"])).days
        if row["state"] != "RESOLVED" and age >= 7:
            add("Revisar una excepción antigua", "días desde la detección", "≥ 7 días", age, [row["id"]])
    for edge in graph["edges"]:
        if edge["count"] >= 3 and edge["median_seconds"] >= 86400:
            add("Revisar un intervalo de proceso", "mediana de tiempo transcurrido", "≥ 1 día y 3 observaciones",
                edge["median_seconds"], [edge["from"], edge["to"]])
    return result[:150]


def safe_cell(value):
    text = packed(value) if isinstance(value, (dict, list)) else "" if value is None else str(value)
    if not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", text) and (
        text.lstrip("\ufeff\u200b \t\r\n").startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))
        or text.startswith(("\t", "\r", "\n"))
    ):
        return "'" + text
    return text


def render(report, format_name):
    if format_name == "json":
        raw = packed(report).encode("utf-8")
    else:
        target = io.StringIO(newline="")
        writer = csv.writer(target)
        writer.writerow(("sección", "fila", "campo", "valor"))
        for key, item in report.items():
            entities = item if isinstance(item, list) else [item]
            for index, row in enumerate(entities, 1):
                fields = row if isinstance(row, dict) else {key: row}
                for field, value in fields.items():
                    writer.writerow([safe_cell(part) for part in (key, index, field, value)])
        raw = target.getvalue().encode("utf-8-sig")
    if len(raw) > MAX_EXPORT_BYTES:
        fail(422, "analytics_export_limit", "El informe supera 4 MiB. Reducí los filtros del snapshot.")
    return raw
