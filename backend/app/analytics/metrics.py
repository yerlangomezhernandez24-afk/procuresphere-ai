"""Calculations and denominators for the published analytical contract."""
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from ..sourcing.common import money, public
from .process import duration, instant, stats

ZERO = Decimal(0)
MATCHED = {"MATCHED", "MATCHED_WITH_TOLERANCE"}

METRICS = {
    "requests": ("Solicitudes registradas", "COUNT(req_id)", "solicitud", "requisitions", "solicitudes", None),
    "approved": ("Solicitudes aprobadas", "COUNT(status=APPROVED)", "solicitud", "requisitions", "solicitudes aprobadas", None),
    "rejected": ("Solicitudes rechazadas", "COUNT(status=REJECTED)", "solicitud", "requisitions", "solicitudes rechazadas", None),
    "approval_time": ("Tiempo de aprobación", "MEDIAN(primer approve − primer submit)", "segundos", "audit_events", "intervalos válidos", None),
    "rfq_open": ("RFQ abiertas", "COUNT(state=OPEN)", "RFQ", "rfqs", "RFQ abiertas", None),
    "participation": ("Participación RFQ", "pares con oferta presentada ÷ invitaciones publicadas", "proporción",
                      "rfq_invitations + quote_revisions", "pares ofertantes", "invitaciones publicadas"),
    "awarding_time": ("Tiempo de adjudicación", "MEDIAN(confirmación − publicación)", "segundos", "rfqs + sourcing_awards",
                      "intervalos válidos", None),
    "orders_issued": ("Órdenes emitidas", "COUNT(issued_at conocido)", "orden", "purchase_orders", "órdenes emitidas", None),
    "orders_open": ("Órdenes abiertas", "COUNT(emitida y aún abierta)", "orden", "purchase_orders", "órdenes abiertas", None),
    "receipt_pending": ("Órdenes con recepción pendiente", "COUNT(orden abierta con alguna línea pendiente)", "orden",
                        "purchase_order_lines", "órdenes con pendientes", None),
    "receipt_partial": ("Recepciones parciales", "COUNT(receipt.partial)", "recepción", "goods_receipts + audit_events", "recepciones parciales", None),
    "receipt_complete": ("Recepciones de cierre", "COUNT(receipt.complete)", "recepción", "goods_receipts + audit_events", "cierres observados", None),
    "delivery_time": ("Tiempo hasta recepción completa", "MEDIAN(cierre de recepción − emisión)", "segundos",
                      "purchase_orders + goods_receipts", "intervalos válidos", None),
    "on_time": ("Órdenes recibidas a tiempo", "recepciones completas antes del fin del día esperado UTC ÷ completas con fecha",
                "proporción", "purchase_orders + goods_receipts", "cierres puntuales", "órdenes completas con fecha"),
    "invoices": ("Facturas registradas", "COUNT(invoice_id)", "factura", "ap_invoices", "facturas registradas", None),
    "invoices_matched": ("Facturas conciliadas", "COUNT(resultado vigente conciliado)", "factura", "ap_invoices + ap_match_runs",
                         "facturas conciliadas", None),
    "exceptions": ("Excepciones abiertas", "COUNT(state ≠ RESOLVED)", "excepción", "ap_exceptions", "excepciones abiertas", None),
    "initial_match": ("Conciliación inicial", "primer intento conciliado ÷ facturas con al menos un intento", "proporción",
                      "ap_match_runs", "primeros éxitos", "facturas con intento"),
    "resolution_time": ("Tiempo de resolución", "MEDIAN(resolución registrada − detección)", "segundos", "ap_exceptions + audit_events",
                        "intervalos válidos", None),
    "allocated": ("Presupuesto autorizado", "SUM(allocated)", "moneda", "budgets", "autorizado", None),
    "reserved": ("Reservas pendientes", "SUM(reserved − committed)", "moneda", "budgets", "reservado sin conversión", None),
    "committed": ("Compromiso abierto", "SUM(committed)", "moneda", "budgets + budget_commitments", "compromiso vigente", None),
    "available": ("Disponibilidad", "SUM(allocated − reserved)", "moneda", "budgets", "saldo disponible", None),
    "ordered_value": ("Importe de órdenes emitidas", "SUM(total) por orden emitida y no cancelada", "moneda", "purchase_orders",
                      "valor ordenado", None),
    "reconciled_value": ("Facturas con conciliación vigente", "SUM(total) por factura conciliada", "moneda",
                         "ap_invoices + ap_match_runs", "valor conciliado", None),
    "rework": ("Retrabajo observado", "SUM(MAX(0, apariciones actividad por caso − 1))", "ocurrencias",
               "eventos canónicos", "repeticiones", None),
    "sla": ("Cumplimiento SLA", "cierres en objetivo ÷ cierres con reloj válido", "proporción", "eventos + políticas SLA",
            "cierres en objetivo", "cierres medibles"),
    "elapsed": ("Duración de caso", "MEDIAN(último evento − primer evento)", "segundos", "eventos canónicos", "intervalos observados", None),
}


def definitions():
    dimensions = ["período de cohorte UTC", "organización", "departamento", "categoría", "proveedor", "moneda", "estado de solicitud"]
    return [{"id": key, "name": label, "description": label + " en el conjunto autorizado del snapshot.",
             "formula": formula, "unit": unit, "granularity": "caso o transición" if source == "eventos canónicos" else source,
             "source": source, "numerator": num, "denominator": denominator, "version": 1,
             "dimensions": dimensions[:3] + ["moneda"] if key in {"allocated", "reserved", "committed", "available"} else dimensions,
             "missing": "Nulo si falta una observación o el denominador es cero.", "owner": "Operación de compras",
             "limits": "Estado al capturar el snapshot. Los importes se separan por moneda y tipo; no representan pagos."}
            for key, (label, formula, unit, source, num, denominator) in METRICS.items()]


def ratio(numerator, denominator):
    return {"value": round(numerator / denominator, 6) if denominator else None,
            "numerator": numerator, "denominator": denominator}


def group(rows, key):
    result = defaultdict(list)
    for row in rows:
        result[row[key]].append(row)
    return result


def event_index(events):
    indexed = defaultdict(list)
    for item in events:
        for kind, identifier in item["objects"].items():
            indexed[(kind, identifier, item["activity"])].append(item["occurred_at"])
    return indexed


def earliest(indexed, kind, identifier, activity):
    values = indexed.get((kind, identifier, activity), [])
    return values[0] if values else None


def calendar_deadline(value):
    return datetime.combine(date.fromisoformat(value) + timedelta(days=1), time(), UTC)


def clock_row(key, identifier, start, end, captured, policy, deadline=None):
    if not start or (not policy and not deadline) or (end and instant(end) < instant(start)):
        state, elapsed, target = "INSUFFICIENT_DATA", None, None
    else:
        begin = instant(start)
        target = deadline if deadline else begin + timedelta(minutes=policy["target_minutes"])
        observed = instant(end) if end else captured
        elapsed = duration(start, observed.isoformat())
        late = observed >= target if deadline else observed > target
        if late:
            state = "BREACHED"
        elif end:
            state = "COMPLETED"
        elif observed >= begin + (target - begin) * .8:
            state = "AT_RISK"
        else:
            state = "WITHIN_TARGET"
    return {"key": key, "case_id": identifier, "state": state, "closed": end is not None, "start": start, "end": end,
            "deadline": target.isoformat() if target else None, "seconds": elapsed, "policy_version": policy["version"] if policy else None}


def sla(data, events, captured):
    observed = instant(captured)
    policies = {item["key"]: item for item in data["policies"]}
    log = event_index(events)
    rows = []

    def add(key, item, start, end, deadline=None):
        rows.append(clock_row(key, item["id"], start, end, observed, policies.get(key), deadline))

    for item in data["requests"]:
        if item["status"] not in {"DRAFT", "CANCELLED", "REJECTED"}:
            add("approval", item, earliest(log, "request", item["id"], "requisition.submit"),
                earliest(log, "request", item["id"], "requisition.approve"))
    quotes = group(data["quotes"], "rfq_id")
    for item in data["rfqs"]:
        if item["opened_at"] and item["state"] != "CANCELLED":
            submitted = [q["submitted_at"] for q in quotes[item["id"]]]
            deadline = instant(item["deadline"]) if item["deadline"] and "rfq_response" not in policies else None
            add("rfq_response", item, item["opened_at"], min(submitted, default=None), deadline)
    for item in data["orders"]:
        if item["issued_at"] and item["state"] != "CANCELLED":
            expected = calendar_deadline(item["expected_on"]) if item["expected_on"] and "receipt" not in policies else None
            add("receipt", item, item["issued_at"], earliest(log, "order", item["id"], "receipt.complete"), expected)
    for item in data["exceptions"]:
        end = max((stamp for activity in ("ap.exception.resolve", "ap.exception.reconciled")
                   for stamp in log.get(("exception", item["id"], activity), ())), default=None)
        add("exception", item, item["created_at"], end if item["state"] == "RESOLVED" else None)
    for item in data["invoices"]:
        start = earliest(log, "invoice", item["id"], "ap.invoice.match")
        decisions = log.get(("invoice", item["id"], "ap.invoice.decision"), ())
        if start:
            add("finance", item, start, next((stamp for stamp in decisions if stamp >= start), None))
    closed = [item for item in rows if item["closed"] and item["state"] in {"COMPLETED", "BREACHED"}]
    return {"rows": rows, "states": dict(Counter(item["state"] for item in rows)),
            "compliance": ratio(sum(item["state"] == "COMPLETED" for item in closed), len(closed)),
            "policies": data["policies"], "calendar": "UTC · tiempo natural sin pausas"}


def money_groups(records, keys, measures):
    totals = defaultdict(lambda: {key: ZERO for key in measures})
    for item in records:
        bucket = totals[tuple(item[key] for key in keys)]
        for measure in measures:
            bucket[measure] += Decimal(item.get(measure) or "0")
    return [{**dict(zip(keys, key, strict=True)), **{k: money(v) for k, v in bucket.items()}}
            for key, bucket in sorted(totals.items())]


def finance(data):
    orders = [item for item in data["orders"] if item["issued_at"] and item["state"] != "CANCELLED"]
    invoices = [item for item in data["invoices"] if item["match_status"] in MATCHED]
    active = [item for item in data["budgets"] if item["active"]]
    order_map = {item["id"]: item for item in orders}
    prices = defaultdict(list)
    for item in data["lines"]:
        if item["order_id"] in order_map and item["unit_cost"]:
            order = order_map[item["order_id"]]
            key = (order["currency"], order["category"], item["description"].strip().casefold(), item["unit"])
            prices[key].append(Decimal(item["unit_cost"]))
    return public({
        "order_totals": money_groups(orders, ["currency"], ["total", "held"]),
        "category": money_groups(orders, ["currency", "category"], ["total", "held"]),
        "department": money_groups(orders, ["currency", "department"], ["total", "held"]),
        "supplier": money_groups(orders, ["currency", "category", "supplier"], ["total", "held"]),
        "reconciled_invoices": money_groups(invoices, ["currency"], ["total"]),
        "received_trend": money_groups([{**item, "month": item["issued_at"][:7]} for item in orders], ["month", "currency"], ["total"]),
        "budgets": money_groups(active, ["currency", "department"], ["allocated", "reserved", "committed", "available"]),
        "budget_rows": active,
        "comparison": [{"currency": k[0], "category": k[1], "description": k[2], "unit": k[3],
                        "count": len(v), "min": min(v), "max": max(v), "spread": max(v)-min(v)}
                       for k, v in sorted(prices.items()) if len(v) >= 2][:100],
        "orders": orders,
        "invoices": invoices,
    })


def performance(data, events):
    receipts = group(data["receipts"], "order_id")
    log = event_index(events)
    matches = group(data["invoices"], "order_id")
    ordered = [item for item in data["orders"] if item["issued_at"] and item["state"] != "CANCELLED"]
    offers = {(item["rfq_id"], item["supplier_id"]): item["submitted_at"] for item in reversed(sorted(
        data["quotes"], key=lambda item: item["submitted_at"]))}
    suppliers = defaultdict(lambda: {"orders": [], "invitations": []})
    for item in ordered:
        suppliers[(item["supplier_id"], item["supplier"], item["category"])]["orders"].append(item)
    for item in data["invitations"]:
        if item["opened_at"]:
            suppliers[(item["supplier_id"], item["supplier"], item["category"])]["invitations"].append(item)
    scorecards = []
    for (identifier, label, category), values in sorted(suppliers.items()):
        orders = values["orders"]
        ends = [(item, earliest(log, "order", item["id"], "receipt.complete")) for item in orders]
        valid = [(order, end) for order, end in ends if end and order["expected_on"]]
        responses = [(item, offers.get((item["rfq_id"], identifier))) for item in values["invitations"]]
        scorecards.append({"id": identifier, "supplier": label, "category": category, "orders": len(orders),
                           "complete": sum(bool(end) for _, end in ends),
                           "receipts": sum(len(receipts[item["id"]]) for item in orders),
                           "receipts_with_rejections": sum(bool(row["has_rejection"]) for item in orders for row in receipts[item["id"]]),
                           "partial": sum(len(log.get(("order", row["id"], "receipt.partial"), [])) for row in orders),
                           "punctual": ratio(sum(instant(end) < calendar_deadline(order["expected_on"]) for order, end in valid), len(valid)),
                           "participation": ratio(sum(bool(stamp) for _, stamp in responses), len(responses)),
                           "response_time": stats([duration(item["opened_at"], stamp) for item, stamp in responses
                                                   if stamp and stamp >= item["opened_at"]]),
                           "invoice_exceptions": sum(inv["status"] == "EXCEPTION_REQUIRED" for item in orders for inv in matches[item["id"]]),
                           "order_ids": [item["id"] for item in orders]})
    return scorecards


def overview(data, events, sla_result):
    orders = data["orders"]
    inv = data["invoices"]
    req = data["requests"]
    issued = [order for order in orders if order["issued_at"]]
    open_orders = [order for order in issued if order["state"] not in {"CLOSED", "CANCELLED", "FULLY_RECEIVED"}]
    pending = {line["order_id"] for line in data["lines"] if Decimal(line["accepted"]) + Decimal(line["cancelled"]) < Decimal(line["quantity"])}
    history = group(data["matches"], "invoice_id")
    log = event_index(events)
    score = performance(data, events)
    counts = Counter(item["activity"] for item in events)
    states = Counter(item["status"] for item in req)
    timings = []
    for item in req:
        first = earliest(log, "request", item["id"], "requisition.submit")
        last = earliest(log, "request", item["id"], "requisition.approve")
        if first and last and last >= first:
            timings.append(duration(first, last))
    opened = {item["id"]: item["opened_at"] for item in data["rfqs"]}
    award_timings = [duration(opened[item["rfq_id"]], item["confirmed_at"]) for item in data["awards"]
                     if item["confirmed_at"] and opened[item["rfq_id"]] and item["confirmed_at"] >= opened[item["rfq_id"]]]
    delivery_timings = []
    punctual = []
    for order in issued:
        end = earliest(log, "order", order["id"], "receipt.complete")
        if end and end >= order["issued_at"]:
            delivery_timings.append(duration(order["issued_at"], end))
            if order["expected_on"]:
                punctual.append(instant(end) < calendar_deadline(order["expected_on"]))
    resolution_timings = [duration(row["start"], row["end"]) for row in sla_result["rows"]
                          if row["key"] == "exception" and row["closed"] and row["start"] and row["end"] >= row["start"]]
    return {"requests": len(req), "request_states": dict(states),
            "approval_time": stats(timings), "rfq_open": sum(item["state"] == "OPEN" for item in data["rfqs"]),
            "awarding_time": stats(award_timings),
            "participation": ratio(sum(item["participation"]["numerator"] for item in score),
                                   sum(item["participation"]["denominator"] for item in score)),
            "orders_issued": len(issued), "orders_open": len(open_orders),
            "receipt_pending": sum(item["id"] in pending for item in open_orders),
            "receipt_partial": counts["receipt.partial"], "receipt_complete": counts["receipt.complete"],
            "delivery_time": stats(delivery_timings), "on_time": ratio(sum(punctual), len(punctual)), "invoices": len(inv),
            "invoices_matched": sum(item["match_status"] in MATCHED for item in inv),
            "exceptions": sum(item["state"] != "RESOLVED" for item in data["exceptions"]),
            "initial_match": ratio(sum(items[0]["status"] in MATCHED for items in history.values()), len(history)),
            "resolution_time": stats(resolution_timings), "sla": sla_result["compliance"],
            "records": {"requests": req, "orders": orders, "invoices": inv, "exceptions": data["exceptions"]}}
