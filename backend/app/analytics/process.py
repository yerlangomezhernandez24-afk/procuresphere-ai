"""Object-linked event reconstruction and directly-follows discovery."""
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
from statistics import mean, median

from ..sourcing.common import packed

ACTIONS = {
    "requisition": ("created", "submit", "review", "approve", "reject", "cancel"),
    "rfq": ("created", "publish", "close", "evaluate", "cancel"),
    "quotation": ("submit", "withdraw"),
    "award": ("proposed", "confirm", "reject"),
    "order": ("created", "submit", "approve", "issue", "acknowledged", "close", "cancel"),
    "ap.invoice": ("create", "validate", "edit", "match", "decision"),
    "ap.exception": ("detect", "resolve", "reconciled", "request_information", "assign", "review"),
    "ap.document": ("upload", "extract", "verify"),
}
BUSINESS = {f"{prefix}.{action}" for prefix, actions in ACTIONS.items() for action in actions}
WORKFLOW = {"execution.queued", "node.waiting", "node.completed", "execution.completed",
            "execution.cancelled", "execution.failed"}
PERSPECTIVES = {
    "request": {"title": "Solicitud a orden", "anchor": "request",
                "boundary": "Solicitud registrada hasta orden emitida o cierre de solicitud.",
                "allowed": {"requisition", "rfq", "quotation", "award", "order"}},
    "order": {"title": "Orden a recepción", "anchor": "order",
              "boundary": "Orden a recepción completa, cierre o cancelación.", "allowed": {"order", "receipt"}},
    "invoice": {"title": "Factura a conciliación", "anchor": "invoice",
                "boundary": "Factura y conciliaciones registradas.", "allowed": {"ap.invoice", "ap.document"}},
    "exception": {"title": "Excepción a resolución", "anchor": "exception",
                   "boundary": "Detección a resolución del expediente.", "allowed": {"ap.exception"}},
    "workflow": {"title": "Ejecución de workflow", "anchor": "workflow",
                  "boundary": "Encolado a estado terminal; excluye intentos técnicos.", "allowed": {"workflow"}},
    "source_to_pay": {"title": "Ciclo Source-to-Pay", "anchor": "request",
                       "boundary": "Cohorte por solicitud, hasta decisión simulada o cierre documentado.",
                       "allowed": {*ACTIONS, "receipt"}},
}


def index(data):
    objects = {}
    for name, kind, parent, key in (
        ("requests", "request", None, None), ("rfqs", "rfq", "request", "req_id"),
        ("quotes", "quotation", "rfq", "rfq_id"), ("awards", "award", "rfq", "rfq_id"),
        ("orders", "order", "request", "req_id"), ("receipts", "receipt", "order", "order_id"),
        ("invoices", "invoice", "order", "order_id"), ("exceptions", "exception", "invoice", "invoice_id"),
        ("workflows", "workflow", "invoice", "invoice_id"),
    ):
        for row in data[name]:
            relationships = objects.get((parent, row.get(key)), {})
            refs = {**relationships, kind: row["id"]}
            if row.get("rfq_id"):
                refs["rfq"] = row["rfq_id"]
            if row.get("supplier_id"):
                refs["supplier"] = row["supplier_id"]
            objects[(kind, row["id"])] = refs
    for item in data["invoices"]:
        if item["document_id"]:
            objects[("document", item["document_id"])] = {
                **objects[("invoice", item["id"])], "document": item["document_id"],
            }
    return objects


AUDIT_RESOURCE = {"requisition": "request", "rfq": "rfq", "quotation": "quotation", "award": "award",
                  "purchase_order": "order", "ap_invoice": "invoice", "ap_exception": "exception",
                  "ap_document": "document"}


def event(item, source, activity, kind, identifier, objects, *, version=None):
    stamp = item["occurred_at"]
    if not stamp or not identifier:
        return None
    return {"id": f"{source}:{item['id']}", "activity": activity, "occurred_at": stamp,
            "recorded_at": stamp if source in {"audit_events", "automation_activity"} else None,
            "source": source, "source_id": str(item["id"]), "source_version": version,
            "resource_type": kind, "resource_id": identifier, "actor_role": item.get("actor_role"),
            "state": item.get("new_state"), "correlation_id": item.get("correlation_id"),
            "causation_id": item.get("causation_id"), "objects": objects}


def canonical(data, audit_log, worker_log):
    linked = index(data)
    result = {}
    findings = defaultdict(list)
    discarded = Counter()
    receipt_states = defaultdict(list)

    def flag(code, ref):
        findings[code].append(ref)

    def add(row):
        if not row:
            flag("missing_event_fields", None)
        elif row["id"] in result:
            flag("duplicate_event", row["id"])
        else:
            result[row["id"]] = row

    for item in audit_log:
        if item["action"] == "receipt.created":
            receipt_states[item["receipt_id"]].append(item)
            discarded["receipt_represented_by_domain"] += 1
            continue
        if item["action"] not in BUSINESS:
            discarded["action_outside_business_allowlist"] += 1
            continue
        kind = AUDIT_RESOURCE.get(item["resource"])
        ref = item["resource_id"]
        if (kind, ref) not in linked:
            flag("unresolved_tenant_reference", item["id"])
            continue
        raw = item["version"]
        add(event(item, "audit_events", item["action"], kind, ref, linked[(kind, ref)],
                  version=int(raw) if raw and raw.isascii() and raw.isdigit() and len(raw) <= 9 else None))
    for receipt in data["receipts"]:
        related = [item for item in receipt_states[receipt["id"]] if item["resource_id"] == receipt["order_id"]]
        metadata = related[0] if len(related) == 1 else {}
        state = metadata.get("new_state")
        activity = {"PARTIALLY_RECEIVED": "receipt.partial", "FULLY_RECEIVED": "receipt.complete"}.get(state, "receipt.recorded")
        if activity == "receipt.recorded":
            flag("receipt_lifecycle_unknown", receipt["id"])
        row = {**metadata, **receipt, "occurred_at": receipt["received_at"]}
        add(event(row, "goods_receipts", activity, "receipt", receipt["id"], linked[("receipt", receipt["id"])]))
    for item in worker_log:
        if item["action"] not in WORKFLOW:
            discarded["technical_workflow_activity"] += 1
            continue
        ref = item["execution_id"]
        if ("workflow", ref) not in linked:
            flag("unresolved_tenant_reference", str(item["id"]))
            continue
        add(event(item, "automation_activity", item["action"], "workflow", ref, linked[("workflow", ref)]))

    for inv in data["invoices"]:
        if not inv["document_id"] or ("document", inv["document_id"]) not in linked:
            flag("invoice_without_document", inv["id"])
    order_currencies = {order["id"]: order["currency"] for order in data["orders"]}
    for inv in data["invoices"]:
        if order_currencies.get(inv["order_id"]) != inv["currency"]:
            flag("currency_mismatch", inv["id"])
    logs = sorted(result.values(), key=lambda item: (instant(item["occurred_at"]), item["id"]))
    seen = set()
    for item in logs:
        scope = item["objects"].get("request"), item["occurred_at"]
        if scope in seen:
            flag("same_timestamp", item["id"])
        seen.add(scope)
    levels = {"duplicate_event": "QUARANTINED", "unresolved_tenant_reference": "QUARANTINED",
              "missing_event_fields": "QUARANTINED", "currency_mismatch": "ERROR", "invoice_without_document": "WARNING",
              "same_timestamp": "INFO", "receipt_lifecycle_unknown": "WARNING"}
    quality = {"examined": len(audit_log) + len(worker_log) + len(data["receipts"]), "accepted": len(logs),
               "excluded": sum(discarded.values()) + sum(len(findings[code]) for code, level in levels.items()
                                                        if level == "QUARANTINED"),
               "exclusions": dict(discarded), "coverage": dict(Counter(item["source"] for item in logs)),
               "findings": [{"code": code, "severity": levels[code], "count": len(items), "examples": items[:8]}
                            for code, items in sorted(findings.items())]}
    return logs, quality


def instant(value):
    return datetime.fromisoformat(value)


def duration(start, end):
    return max(0, round((instant(end) - instant(start)).total_seconds()))


def stats(values):
    if not values:
        return {"count": 0, "mean_seconds": None, "median_seconds": None, "p90_seconds": None}
    data = sorted(values)
    return {"count": len(data), "mean_seconds": round(mean(data), 2), "median_seconds": median(data),
            "p90_seconds": data[(9 * len(data) + 9) // 10 - 1] if len(data) >= 10 else None}


def cases(data, events, perspective):
    spec = PERSPECTIVES[perspective]
    groups = defaultdict(list)
    orders_by_request = defaultdict(list)
    invoices_by_order = defaultdict(list)
    for order in data["orders"]:
        orders_by_request[order["req_id"]].append(order)
    for invoice in data["invoices"]:
        invoices_by_order[invoice["order_id"]].append(invoice)
    for item in events:
        key = item["objects"].get(spec["anchor"])
        namespace = "workflow" if item["resource_type"] == "workflow" else item["activity"].rsplit(".", 1)[0]
        if key and namespace in spec["allowed"]:
            groups[key].append(item)
    terminal_orders = {"FULLY_RECEIVED", "CLOSED", "CANCELLED"}
    terminal_invoices = {"SIMULATED_READY", "REJECTED"}
    dataset = {"request": "requests", "order": "orders", "invoice": "invoices",
               "exception": "exceptions", "workflow": "workflows"}[spec["anchor"]]
    result = []
    for row in data[dataset]:
        state = row.get("state", row.get("status"))
        terminal = state in {"REJECTED", "CANCELLED"}
        orders = orders_by_request[row["id"]]
        if perspective == "request":
            terminal |= any(item["issued_at"] for item in orders)
        elif perspective == "source_to_pay":
            terminal |= bool(orders) and all(
                item["state"] == "CANCELLED" or (
                    item["state"] in terminal_orders and bool(invoices_by_order[item["id"]])
                    and all(inv["status"] in terminal_invoices for inv in invoices_by_order[item["id"]])
                ) for item in orders
            )
        elif perspective == "order":
            terminal |= state in terminal_orders
        elif perspective == "invoice":
            terminal |= bool(row["match_status"])
        elif perspective == "exception":
            terminal = state == "RESOLVED"
        else:
            terminal = state in {"COMPLETED", "FAILED", "CANCELLED"}
        log = groups[row["id"]]
        sequence = [item["activity"] for item in log]
        digest = sha256(packed(sequence).encode()).hexdigest()[:16]
        result.append({"id": row["id"], "state": state, "complete": terminal, "events": log, "sequence": sequence,
                       "variant": digest if log else None, "elapsed_seconds": duration(log[0]["occurred_at"],
                           log[-1]["occurred_at"]) if len(log) > 1 else None,
                       "reference": row.get("number", row.get("invoice_number", row["id"]))})
    return result


def discover(population):
    nodes = defaultdict(Counter)
    edges = defaultdict(lambda: {"times": [], "cases": set()})
    variants = defaultdict(list)
    observed = [case for case in population if case["events"]]
    for case in observed:
        log = case["events"]
        sequence = case["sequence"]
        variants[case["variant"]].append(case)
        for activity, count in Counter(sequence).items():
            nodes[activity].update({"occurrences": count, "cases": 1, "rework": count - 1})
        nodes[sequence[0]]["starts"] += 1
        nodes[sequence[-1]]["ends"] += 1
        for left, right in zip(log, log[1:], strict=False):
            edge = edges[(left["activity"], right["activity"])]
            edge["times"].append(duration(left["occurred_at"], right["occurred_at"]))
            edge["cases"].add(case["id"])
    counts = [{ "activity": activity, **dict(count)} for activity, count in sorted(nodes.items())]
    trans = [{"from": left, "to": right, "occurrences": len(item["times"]), "cases": len(item["cases"]),
              **stats(item["times"])} for (left, right), item in sorted(edges.items())]
    return {"cases": len(population), "observed": len(observed), "complete": sum(case["complete"] for case in population),
            "missing_events": len(population) - len(observed), "nodes": counts, "edges": trans,
            "duration": stats([case["elapsed_seconds"] for case in observed if case["elapsed_seconds"] is not None]),
            "variants": [{"id": key, "sequence": group[0]["sequence"], "count": len(group), "population": len(observed),
                          "complete": sum(case["complete"] for case in group), "case_ids": [case["id"] for case in group],
                          "seconds": stats([case["elapsed_seconds"] for case in group if case["elapsed_seconds"] is not None])}
                         for key, group in sorted(variants.items(), key=lambda pair: (-len(pair[1]), pair[0]))]}
