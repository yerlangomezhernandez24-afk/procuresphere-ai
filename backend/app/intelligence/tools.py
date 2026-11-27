from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5

from ..enterprise import budgets, requisitions
from ..enterprise.core import fail, one, rows
from ..payables import documents, invoices, matching
from ..sourcing import awards, orders, rfqs, suppliers
from . import knowledge
from .contracts import AgentName, Citation, Retrieval, Scope, ToolView
from .evidence import claim
from .financial import linked_records


def evidence(kind, identifier, revision, title, passage, data, *, proof=None, page=None, field=None):
    fingerprint = proof or knowledge.digest(data)
    return Citation(id=uuid5(NAMESPACE_URL, f"procuresphere:{kind}:{identifier}:{revision}:{fingerprint}:{field or title}"),
                    kind=kind, resource_id=identifier, revision=revision, digest=fingerprint,
                    title=title[:180], passage=passage[:2000], page=page, field=field)


def retrieval(facts, *citations, claims=(), limitations=()):
    return Retrieval(state="EVIDENCE" if citations else "INSUFFICIENT", evidence=list(citations), facts=facts,
                     claims=list(claims), limitations=list(limitations))


def document(db, actor, scope):
    doc = documents.get_document(db, actor, scope.resource_id)
    extracted = documents.extraction(doc["id"], db, actor)
    facts = {"method": extracted["method"] if extracted else None, "document_kind": doc["kind"],
             "mime": doc["mime"], "version": doc["version"], "document_sha256": doc["sha256"]}
    if not extracted:
        return retrieval(facts)
    result = extracted["result"]
    facts.update(issues=result["issues"], extraction_version=extracted["document_version"])
    if doc["kind"] == "INVOICE":
        from .review import document_payload, financial_validation
        facts["financial"] = financial_validation(document_payload(extracted, []))
    fields = result["fields"]
    if scope.query:
        term = scope.query.casefold().replace(" ", "_").strip()
        fields = [item for item in fields if term in item["field"].casefold()]
        if not fields:
            return retrieval(facts, limitations=("La extracción no contiene el campo solicitado.",))
    if not scope.query:
        priority = {"invoice_number": 0, "currency": 1, "reported_total": 2, "due_on": 3, "issued_on": 4}
        fields = sorted(fields, key=lambda item: priority.get(item["field"], 5))
    cites = [evidence("document", doc["id"], extracted["document_version"], item["field"],
                      f'{item["field"]}: {item["normalized"]} · {item["fragment"] or item["original"]}',
                      {}, proof=doc["sha256"], page=item["page"], field=item["field"]) for item in fields[:5]]
    return retrieval(facts, *cites,
                     claims=[claim(cite, item["field"], str(item["normalized"])) for cite, item in zip(cites, fields[:5], strict=True)],
                     limitations=("Los valores extraídos conservan procedencia y pueden requerir revisión humana.",))


def policy(db, actor, scope):
    return knowledge.search(db, actor, scope.query)


def reconciliation(db, actor, scope, *, canonical=True):
    invoice = invoices.invoice_row(db, actor, scope.resource_id)
    match = invoices.read_match(db, actor, invoice)
    order = orders.find_order(db, actor.org_id, invoice["order_id"])
    fact = {"invoice_id": invoice["id"], "invoice_number": invoice["invoice_number"],
            "invoice_status": invoice["status"], "invoice_version": invoice["version"],
            "currency": invoice["currency"], "invoice_total": str(invoice["total"]),
            "order_id": order["id"], "order_number": order["number"], "order_version": order["version"],
            "order_currency": order["currency"],
            "reconciliation": match["status"] if match else None,
            "match_id": match["id"] if match else None, "missing_receipt": []}
    document_row = documents.get_document(db, actor, invoice["document_id"]) if invoice["document_id"] else None
    fact["document_version"] = document_row["version"] if document_row else None
    fact["document_hash"] = document_row["sha256"] if document_row else None
    if canonical:
        policy = matching.policy(db, actor)
        fact.update(linked_records(db, actor, invoice, order, document_row, match, policy))
        if not document_row:
            return retrieval(fact, limitations=("Falta el documento oficial de la factura.",))
        if match and match["policy_version"] != policy["version"]:
            return retrieval({**fact, "stale": True}, limitations=("El resultado registrado usa una política anterior.",))
    if (not match or not document_row or match["invoice_revision"] != invoice["content_version"]
            or match["order_version"] != order["version"]
            or str(match["result"]["order_id"]) != str(order["id"])
            or str(match["result"]["document_id"]) != str(document_row["id"])
            or match["result"]["document_version"] != document_row["version"]):
        return retrieval({**fact, "stale": bool(match)},
                         limitations=("Falta una conciliación vigente del expediente.",))
    result = match["result"]
    issues = {row["code"] for row in result["issues"]}
    if canonical:
        fact.update(engine=result["engine"], differences=result["issues"], tolerated_differences=result["tolerated"])
    lines = []
    for item in result["lines"]:
        outstanding = max(Decimal("0"), Decimal(item["invoiced"]) - Decimal(item["available"]))
        line = {key: item[key] for key in (
            "position", "order_position", "ordered", "invoiced", "received", "available", "unit",
            "previously_invoiced", "expected_total", "invoice_total", "receipt_ids",
        )}
        line["missing"] = format(outstanding.normalize(), "f")
        lines.append(line)
        if outstanding and {"QUANTITY_MISMATCH", "MISSING_RECEIPT"} & issues:
            fact["missing_receipt"].append(line)
    fact.update(lines=lines, issue_codes=sorted(issues), policy_version=match["policy_version"],
                approval_authority="INDEPENDENT_HUMAN", coverage_complete=0 < len(lines) <= 2
                and all(line["expected_total"] is not None for line in lines))
    fact["open_cases"] = rows(db, """SELECT id,code,version,state FROM ap_exceptions
        WHERE org_id=:org AND invoice_id=:id AND state<>'RESOLVED' ORDER BY id LIMIT 30""",
        org=actor.org_id, id=invoice["id"])
    title = f"Conciliación de {invoice['invoice_number']}"
    basic = evidence("invoice", invoice["id"], invoice["version"], title,
                     f"Factura {invoice['invoice_number']} · orden {order['number']}. Estado {invoice['status']}. "
                     f"Conciliación {match['status']}. Total {invoice['total']} {invoice['currency']}. "
                     f"Excepciones: {', '.join(sorted(issues)) or 'sin diferencias'}.", fact, field="status")
    citations = [basic]
    claims = [claim(basic, key, str(fact[key])) for key in ("invoice_id", "order_id", "invoice_status", "reconciliation")]
    claims.append(claim(basic, "invoice_total", fact["invoice_total"], currency=fact["currency"]))
    for item in lines[:4]:
        prefix = f"line.{item['position']}"
        line_citation = evidence("invoice", invoice["id"], invoice["version"], f"Línea {item['position']}",
            f"Orden línea {item['order_position']}, unidad {item['unit']}. Ordenadas {item['ordered']}; "
            f"facturadas {item['invoiced']}; aceptadas {item['received']}; disponibles {item['available']}; "
            f"faltan {item['missing']}. Importe facturado {item['invoice_total']} {fact['currency']}; "
            f"esperado {item['expected_total']} {order['currency']}.", fact, field=prefix)
        citations.append(line_citation)
        claims.extend(claim(line_citation, f"{prefix}.{key}", str(item[key]), unit=item["unit"])
                      for key in ("ordered", "invoiced", "received", "available", "missing"))
        for key, currency in (("invoice_total", fact["currency"]), ("expected_total", order["currency"])):
            if item[key] is not None:
                claims.append(claim(line_citation, f"{prefix}.{key}", str(item[key]), currency=currency))
    limitations = () if fact["coverage_complete"] else ("La revisión humana dispone de todas las líneas oficiales.",)
    return retrieval(fact, *citations, claims=claims, limitations=limitations)


def risk(db, actor, scope):
    invoice = invoices.invoice_row(db, actor, scope.resource_id)
    cases = rows(db, """SELECT id,code,state,severity,version,invoice_position FROM ap_exceptions
       WHERE org_id=:org AND invoice_id=:id AND state<>'RESOLVED'
       ORDER BY severity DESC,code,id LIMIT 5""", org=actor.org_id, id=scope.resource_id)
    return retrieval({"invoice_status": invoice["status"], "signals": cases},
        *(evidence("exceptions", item["id"], item["version"], "Señal de revisión " + item["code"],
                    f"Coincidencia o inconsistencia registrada: {item['code']}. Severidad {item['severity']}. "
                    f"Estado {item['state']}. Posición {item['invoice_position']}.", item) for item in cases))


def quotations(db, actor, scope):
    record = rfqs.find_rfq(db, actor.org_id, scope.resource_id)
    if record["state"] not in {"CLOSED", "EVALUATING", "AWARDED"}:
        return retrieval({"rfq_state": record["state"]})
    compared = awards.compare(scope.resource_id, awards.Evaluation(), db, actor)
    eligible = [row for row in compared["offers"] if row["score"] is not None][:5]
    found = [{"supplier": row["supplier"], "score": row["score"], "total": row["total"],
              "lead_days": row["lead_days"], "revision": row["revision"]} for row in eligible]
    facts = {"method": compared["method"], "currency": compared["currency"], "weights": compared["weights"],
             "eligible": found, "recommendation_from_scores": found[0]["supplier"] if found else None}
    return retrieval(facts, *(evidence("rfq", record["id"], record["version"], row["supplier"],
        f"Oferta elegible de {row['supplier']}. {compared['currency']} {row['total']}. "
        f"Entrega {row['lead_days']} días. Puntuación empresarial {row['score']}.", facts, field=str(row["id"]))
        for row in eligible))


def purchase_order(db, actor, scope):
    record = orders.find_order(db, actor.org_id, scope.resource_id)
    parts = orders.lines_for(db, record)[:8]
    facts = {"number": record["number"], "state": record["state"], "currency": record["currency"],
             "lines": [{"position": row["position"], "accepted": row["accepted"], "pending": row["pending"]}
                       for row in parts]}
    pending = sum(row["pending"] for row in parts)
    return retrieval(facts, evidence("order", record["id"], record["version"], f"Orden {record['number']}",
        f"Estado {record['state']}. Cantidad pendiente de recepción en las líneas consultadas: {pending}.", facts))


def requisition(db, actor, scope):
    record = requisitions.requisition_view(db, actor, scope.resource_id).model_dump(mode="json")
    head = record.get("requisition") or record
    facts = {k: head[k] for k in ("status", "state", "number", "currency", "total", "version", "priority") if k in head}
    return retrieval(facts, evidence("request", scope.resource_id, head["version"], "Solicitud de compra",
                                      "Resumen del expediente: " + knowledge.packed(facts), facts))


def budget(db, actor, scope):
    record = budgets.get_budget(scope.resource_id, db, actor).model_dump(mode="json")
    fields = {k: record[k] for k in ("currency", "allocated", "reserved", "committed", "available", "version") if k in record}
    return retrieval(fields, evidence("budget", scope.resource_id, record["version"], "Saldo presupuestario",
                                      "Valores del presupuesto: " + knowledge.packed(fields), fields))


def supplier(db, actor, scope):
    record = suppliers.supplier(db, actor.org_id, scope.resource_id)
    fields = {k: record[k] for k in ("trade_name", "state", "version", "code") if k in record}
    return retrieval(fields, evidence("supplier", scope.resource_id, record["version"], "Ficha de proveedor",
                                      "Estado de homologación y referencia: " + knowledge.packed(fields), fields))


def spend(db, actor, _scope):
    values = rows(db, """SELECT currency,SUM(allocated) AS allocated,SUM(reserved) AS reserved,
               SUM(committed) AS committed,SUM(allocated-reserved-committed) AS available
               FROM budgets WHERE org_id=:org AND active GROUP BY currency ORDER BY currency LIMIT 12""",
               org=actor.org_id)
    active = one(db, """SELECT count(*) AS count FROM budget_commitments WHERE org_id=:org AND held>0""",
                 org=actor.org_id)
    facts = {"budget_by_currency": values, "active_commitments": active["count"], "scope": "ACTIVE_BUDGETS"}
    return retrieval(facts, *(evidence("spend", actor.org_id, 1, f"Presupuestos activos en {row['currency']}",
                            "Agregado de presupuestos vigentes: " + knowledge.packed(row), facts, field=row["currency"])
                            for row in values[:5]))


@dataclass(frozen=True)
class Tool:
    permission: str
    description: str
    handler: Callable[..., Retrieval]
    resource_kind: str
    agents: tuple[AgentName, ...]
    resource: bool = True
    accepts_query: bool = False
    timeout_ms: int = 2500


TOOLS = {
    "get_document_passage": Tool("ap.read", "Lee un campo de extracción y su fragmento original, o un resumen general.",
                                document, "document", ("document",), accepts_query=True),
    "search_authorized_policies": Tool("ai.use", "Busca cláusulas vigentes en la organización de la sesión.",
                                     policy, "policy", ("policy", "copilot"), resource=False, accepts_query=True),
    "get_reconciliation_result": Tool("ap.read", "Lee la última conciliación registrada con cantidades, importes y excepciones.",
                                     reconciliation, "invoice", ("reconciliation", "copilot")),
    "compare_eligible_quotations": Tool("procurement.read", "Lee puntuaciones empresariales de ofertas elegibles de una RFQ.",
                                       quotations, "rfq", ("supplier",)),
    "list_authorized_exceptions": Tool("ap.read", "Lee señales de revisión activas del expediente de una factura.",
                                      risk, "invoice", ("risk",)),
    "get_purchase_order": Tool("procurement.read", "Lee estado y recepciones de una orden.", purchase_order, "order", ("copilot",)),
    "get_purchase_request": Tool("ai.use", "Lee una solicitud con los permisos de requisiciones.",
                                 requisition, "request", ("copilot",)),
    "get_budget_summary": Tool("budget.read", "Lee saldo y reservas de un presupuesto.",
                              budget, "budget", ("copilot",)),
    "get_supplier_profile": Tool("procurement.read", "Lee datos básicos de un proveedor.",
                                 supplier, "supplier", ("copilot",)),
    "get_spend_summary": Tool("commitment.read", "Agrupa presupuestos activos y compromisos vigentes por moneda.",
                              spend, "organization", ("spend",), resource=False),
}


def invoke(db, actor, tool, scope: Scope, *, agent=None, legacy_snapshot=False):
    actor.require("ai.use")
    spec = TOOLS.get(tool)
    if spec is None:
        fail(404, "tool_not_registered", "La herramienta no está registrada.")
    actor.require(spec.permission)
    if agent is not None and agent not in spec.agents:
        fail(403, "tool_agent_forbidden", "La herramienta no corresponde a la tarea seleccionada.")
    if (spec.resource != (scope.resource_id is not None) or (scope.query and not spec.accepts_query)
            or (tool == "search_authorized_policies" and not scope.query)):
        fail(422, "tool_scope_invalid", "El alcance no coincide con el contrato de la herramienta.")
    if actor.supplier_id is not None:
        fail(403, "supplier_scope", "Las herramientas están limitadas a cuentas internas.")
    if legacy_snapshot and tool == "get_reconciliation_result":
        return reconciliation(db, actor, scope, canonical=False)
    return spec.handler(db, actor, scope)


def catalog(actor):
    actor.require("ai.use")
    return [ToolView(name=name, description=spec.description, permission=spec.permission, resource_required=spec.resource,
                     authorized_agents=list(spec.agents), resource_kind=spec.resource_kind, timeout_ms=spec.timeout_ms,
                     argument_schema=Scope.model_json_schema(),
                     expected_errors=["forbidden", "tool_scope_invalid", "resource_not_found", "tool_timeout"])
            for name, spec in TOOLS.items() if actor.has(spec.permission)]

