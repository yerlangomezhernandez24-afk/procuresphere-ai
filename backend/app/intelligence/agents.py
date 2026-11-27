from dataclasses import dataclass

from ..enterprise.core import one
from ..sourcing.common import public
from .capabilities import EVIDENCE_READY, GENERATION_BLOCKED
from .contracts import AgentView, Output, Scope
from .evidence import evidence_outcome, preflight, validate
from .model import DIGEST, ModelFailure
from .tools import TOOLS, invoke


@dataclass(frozen=True)
class Agent:
    title: str
    description: str
    tool: str | None
    prompt: str
    independent_review: bool = False


AGENTS = {
    "document": Agent("Inteligencia documental", "Prioriza campos respaldados y advierte faltantes.",
                      "get_document_passage", "Selecciona los campos principales de identificación o totales de esta factura."),
    "policy": Agent("Políticas y cumplimiento", "Recupera políticas vigentes y se abstiene ante conflicto.",
                    "search_authorized_policies", ""),
    "supplier": Agent("Inteligencia de proveedores", "Explica la comparación determinista y la mejor oferta elegible.",
                      "compare_eligible_quotations", "Selecciona la oferta elegible de mayor puntuación registrada."),
    "reconciliation": Agent("Investigación de conciliación", "Vincula diferencias de recepción con evidencia vigente.",
                            "get_reconciliation_result",
                            "Selecciona los pasajes de una diferencia de recepción y el estado de conciliación.", True),
    "risk": Agent("Investigación de riesgo", "Prioriza señales de excepción sin atribuir conductas.",
                  "list_authorized_exceptions", "Selecciona las señales de revisión más relevantes para documentar el caso."),
    "copilot": Agent("Copilot de compras", "Responde en un ámbito de negocio seleccionado y cita el expediente.",
                     None, ""),
    "spend": Agent("Inteligencia de gasto", "Explica saldos y compromisos vigentes separados por moneda.",
                   "get_spend_summary", "Selecciona las cifras de presupuesto y compromisos disponibles por moneda."),
}
CONTRACT_VERSION = 3
APPROVED = "MODEL_GO_FOR_LIMITED_DEMO"
INTENTS = {"order": "get_purchase_order", "request": "get_purchase_request", "policy": "search_authorized_policies",
           "reconciliation": "get_reconciliation_result", "supplier": "get_supplier_profile", "budget": "get_budget_summary"}


def selected_tool(agent, intent):
    return AGENTS[agent].tool or INTENTS[intent]


def evaluate_status(db, org, agent, digest, *, tool=None):
    if not digest:
        return "MODEL_EVALUATION_PENDING"
    result = one(db, """SELECT verdict,metrics FROM ai_evaluations WHERE org_id=:org AND agent=:agent
                 AND model_digest=:digest ORDER BY created_at DESC,id DESC LIMIT 1""",
                 org=org, agent=agent, digest=digest)
    if not result:
        return "MODEL_EVALUATION_PENDING"
    if result["verdict"] == "NO_GO":
        return "MODEL_NO_GO"
    if (result["metrics"].get("contract_version") == CONTRACT_VERSION
            and result["metrics"].get("evaluation_scope") == "runtime_limited"
            and (tool is None or tool in result["metrics"].get("tools", []))):
        return APPROVED
    return "HISTORICAL_DEMO_ONLY"


def catalog(db, actor):
    actor.require("ai.use")
    values = []
    for name, agent in AGENTS.items():
        tools = [agent.tool] if agent.tool else list(INTENTS.values())
        allowed = [tool for tool in tools if actor.has(TOOLS[tool].permission)]
        if allowed:
            values.append(AgentView(agent=name, title=agent.title, description=agent.description, version=CONTRACT_VERSION,
                          tools=allowed, permissions=sorted({TOOLS[tool].permission for tool in allowed}),
                          requires_human=agent.independent_review, evaluation=evaluate_status(db, actor.org_id, name, DIGEST)))
    return values


def load_context(db, actor, entry):
    tool = selected_tool(entry["agent"], entry["intent"])
    query = entry["question"] if tool in {"search_authorized_policies", "get_document_passage"} else ""
    context = invoke(db, actor, tool, Scope(resource_id=entry["resource_id"], query=query), agent=entry["agent"],
                     legacy_snapshot=entry.get("agent_version", CONTRACT_VERSION) < CONTRACT_VERSION)
    return tool, context


TASKS = {
    "get_document_passage": "Cita el campo solicitado y su fragmento original. No deduzcas valores sin extracción.",
    "search_authorized_policies": "Exige que la cláusula responda a la consulta; compartir vocabulario no basta.",
    "compare_eligible_quotations": "Para una recomendación cita solo la oferta con mayor puntuación empresarial elegible.",
    "get_reconciliation_result": "Cita el estado y cada línea con cantidades oficiales e importes.",
    "list_authorized_exceptions": "Cita señales explícitas y no atribuyas fraude a una señal.",
    "get_spend_summary": "Selecciona solo la moneda y periodo preguntados. No calcules proyecciones.",
}


def baseline(context, *, outcome=None, evaluation="MODEL_EVALUATION_PENDING", origin=None):
    outcome = outcome or context.state
    if origin is None:
        if outcome == "HUMAN_REVIEW_REQUIRED":
            origin = "HUMAN_REVIEW_REQUIRED"
        elif context.state != "EVIDENCE" or outcome == "INSUFFICIENT":
            origin = "INSUFFICIENT_EVIDENCE"
        else:
            origin = "DOMAIN_SUMMARY"
    return Output(outcome=outcome, authority="DOMAIN", facts=public(context.facts), origin=origin,
                  citations=context.evidence, claims=context.claims, limitations=context.limitations,
                  model_evaluation=evaluation)


def operational_result(entry, tool, context):
    outcome = evidence_outcome(tool, context, question=entry["question"]) or EVIDENCE_READY
    if outcome == "INSUFFICIENT" and context.state == "EVIDENCE":
        context = context.model_copy(update={"limitations": [*context.limitations,
            "El agregado disponible solo cubre presupuestos activos por moneda, sin series ni conversiones."]})
    return baseline(context, outcome=outcome, evaluation=GENERATION_BLOCKED)


def selection(entry, context, adapter, evaluation):
    tool = selected_tool(entry["agent"], entry.get("intent"))
    blocked = preflight(tool, context, evaluation, question=entry["question"])
    if blocked:
        if context.state == "EVIDENCE" and blocked == "INSUFFICIENT":
            context = context.model_copy(update={"limitations": [*context.limitations,
                "El agregado disponible solo cubre presupuestos activos por moneda, sin series ni conversiones."]})
        return baseline(context, outcome=blocked, evaluation=evaluation), None
    prompt = TASKS.get(tool, "Cita un hecho explícito del tipo de expediente indicado.")
    question = entry["question"] or AGENTS[entry["agent"]].prompt or prompt
    passages = [citation.passage for citation in context.evidence]
    if hasattr(adapter, "select_for"):
        inference = adapter.select_for(prompt, question, passages)
    else:
        inference = adapter.select(question, passages)
    try:
        chosen, claims = validate(tool, context, inference.output)
    except ModelFailure as failure:
        failure.inference = inference
        raise
    if not chosen:
        return baseline(context, outcome="MODEL_ABSTAINED", evaluation=evaluation,
                        origin="INSUFFICIENT_EVIDENCE"), inference
    return Output(outcome="SUPPORTED", authority="EVIDENCE_ASSISTED", facts=public(context.facts),
                  citations=chosen, claims=claims, limitations=context.limitations, origin="GENERATION_VALIDATED",
                  generator_references=inference.output.references, model_evaluation=evaluation), inference
