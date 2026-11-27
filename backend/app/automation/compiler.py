import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from ..workflows.contracts import (
    DelayConfig,
    EmptyConfig,
    Graph,
    Issue,
    NotificationConfig,
    ReceiptWaitConfig,
    ReviewInvoiceConfig,
    Rule,
    Validation,
)
from ..workflows.validation import validate_graph
from .contracts import CatalogItem

RUNTIME = 1
MAX_NODES = 40
MAX_EDGES = 100


@dataclass(frozen=True)
class Spec:
    name: str
    category: str
    description: str
    config: type
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    permissions: tuple[str, ...] = ()
    effect: str = "Ninguno"


REGISTRY = {
    "ai_investigate": Spec("Consultar evidencia de conciliación", "Inteligencia local",
                           "Lee el expediente oficial y continúa por la ruta de revisión manual.",
                           EmptyConfig, ("reconciliation",), ("yes", "no"), ("ap.read",),
                           "Lectura del resultado registrado"),
    "start": Spec("Inicio", "Control", "Inicia sobre una factura autorizada.", EmptyConfig, ("invoice",), ("next",)),
    "end": Spec("Fin", "Control", "Cierra la ejecución.", EmptyConfig, (), ()),
    "condition": Spec("Condición", "Control", "Evalúa campos permitidos y selecciona una rama.",
                      Rule, ("invoice", "reconciliation"), ("yes", "no")),
    "inspect_invoice": Spec("Consultar factura", "Facturación", "Obtiene estado, importe y señales de duplicidad.",
                            EmptyConfig, ("invoice",), ("next",), ("ap.read",)),
    "reconcile": Spec("Conciliar factura", "Facturación", "Ejecuta la conciliación de orden, factura y recepciones.",
                      EmptyConfig, ("invoice",), ("next",), ("ap.match",), "Conciliación y excepciones del módulo AP"),
    "wait_receipt": Spec("Esperar recepción", "Esperas", "Espera una recepción posterior para la misma orden.",
                         ReceiptWaitConfig, ("reconciliation",), ("next", "timeout")),
    "delay": Spec("Pausa programada", "Esperas", "Reanuda la ejecución después del plazo configurado.",
                  DelayConfig, (), ("next",)),
    "review_invoice": Spec("Revisión financiera", "Intervención humana", "Requiere una decisión independiente.",
                           ReviewInvoiceConfig, ("reconciliation",), ("yes", "no", "information", "timeout"),
                           ("ap.decide (persona revisora)",), "Tarea humana y decisión financiera simulada"),
    "notification": Spec("Aviso interno", "Integración local", "Registra un aviso en el historial del proceso.",
                         NotificationConfig, (), ("next",), effect="Registro local en la auditoría"),
    "summary": Spec("Resumen de ejecución", "Integración local", "Registra el estado del expediente.",
                    EmptyConfig, ("invoice",), ("next",), effect="Resultado estructurado en la ejecución"),
}
FIELDS = {
    "invoice_state": "text", "order_state": "text", "currency": "text", "total": "decimal",
    "duplicate": "boolean", "has_exceptions": "boolean", "reconciliation": "text", "review_state": "text", "missing_receipt": "boolean",
}
ORDERED = {"greater_than", "greater_than_or_equal", "less_than", "less_than_or_equal"}


def pack(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)


def digest(artifact):
    return hashlib.sha256(pack(artifact).encode("utf-8")).hexdigest()


def catalog():
    return [CatalogItem(kind=kind, name=spec.name, category=spec.category, description=spec.description,
                        version=RUNTIME, config=spec.config.model_json_schema(), inputs=list(spec.inputs),
                        outputs=list(spec.outputs), permissions=list(spec.permissions), simulation=True,
                        attempts=3, effect=spec.effect) for kind, spec in REGISTRY.items()]


def compile_graph(graph: Graph):
    issues = list(validate_graph(graph).issues)
    if len(graph.nodes) > MAX_NODES or len(graph.edges) > MAX_EDGES:
        issues.append(Issue(code="runtime_size", message=f"Usá hasta {MAX_NODES} nodos y {MAX_EDGES} conexiones."))
    predecessors = defaultdict(list)
    for edge in graph.edges:
        predecessors[edge.target].append(edge.source)
    nodes = {node.id: node for node in graph.nodes}
    for node in graph.nodes:
        if node.type not in REGISTRY or (node.type == "condition" and node.config.expression is None):
            issues.append(Issue(code="design_only_node", node_id=node.id,
                                message="Configurá un nodo ejecutable del catálogo."))
    if not issues:
        observed: dict[str, bool] = {}
        pending = list(nodes)
        while pending:
            ready = [node_id for node_id in pending if all(parent in observed for parent in predecessors[node_id])]
            for node_id in ready:
                node = nodes[node_id]
                parents = predecessors[node_id]
                has_match = bool(parents) and all(observed[parent] for parent in parents)
                if node.type in {"wait_receipt", "review_invoice", "ai_investigate"} and not has_match:
                    issues.append(Issue(code="missing_reconciliation", node_id=node_id,
                                        message="Toda ruta hacia este nodo debe pasar por una conciliación."))
                observed[node_id] = has_match or node.type == "reconcile"
            pending = [node_id for node_id in pending if node_id not in observed]
    validation = Validation(valid=not issues, issues=issues)
    if issues:
        return validation, None
    branches = defaultdict(dict)
    for edge in graph.edges:
        branches[edge.source][edge.source_handle] = edge.target
    artifact = {
        "runtime": RUNTIME, "start": next(node.id for node in graph.nodes if node.type == "start"),
        "nodes": {
            node.id: {
                "kind": node.type,
                "config": (node.config.expression if node.type == "condition" else node.config).model_dump(mode="json"),
                "branches": dict(branches[node.id]),
            }
            for node in graph.nodes
        },
    }
    return validation, artifact


def condition(config, context):
    field, operation, value = config["field"], config["operator"], config["value"]
    actual = context.get(field)
    same_currency = field != "total" or context.get("currency") == config["currency"]
    if operation == "exists":
        result = actual is not None
    elif actual is None or not same_currency:
        result = False
    elif operation == "in":
        result = actual in value
    elif operation == "equals":
        result = Decimal(actual) == Decimal(value) if field == "total" else actual == value
    elif operation == "not_equals":
        result = Decimal(actual) != Decimal(value) if field == "total" else actual != value
    else:
        left, right = Decimal(actual), Decimal(value)
        result = {"greater_than": left > right, "greater_than_or_equal": left >= right,
                  "less_than": left < right, "less_than_or_equal": left <= right}[operation]
    branch = "yes" if result else "no"
    return branch, {"rule": config, "input": actual, "same_currency": same_currency,
                    "result": result, "branch": branch, "contract": RUNTIME}


def simulate(artifact, sample):
    context = {"currency": sample.currency, "total": sample.total, "duplicate": sample.duplicate,
               "invoice_state": sample.invoice_state, "order_state": sample.order_state}
    items = []
    node_id = artifact["start"]
    while node_id:
        node = artifact["nodes"][node_id]
        kind = node["kind"]
        spec = REGISTRY[kind]
        branch, evidence = "next" if spec.outputs else None, {"planned_effect": spec.effect}
        if kind == "condition":
            branch, evidence = condition(node["config"], context)
        elif kind == "reconcile":
            outcome = "BLOCKED" if sample.duplicate else sample.outcome
            approved = outcome in {"MATCHED", "MATCHED_WITH_TOLERANCE"}
            context.update(reconciliation=outcome, has_exceptions=not approved, missing_receipt=outcome == "PARTIAL_MATCH",
                           invoice_state="REVIEW_PENDING" if approved else "EXCEPTION_REQUIRED")
            evidence["sample_outcome"] = outcome
        elif kind == "ai_investigate":
            branch = "no"
            evidence["simulation"] = "La ruta manual no invoca inferencia."
        elif kind == "wait_receipt":
            branch = "next" if sample.receipts else "timeout"
        elif kind == "review_invoice":
            decision = sample.decision if context.get("invoice_state") == "REVIEW_PENDING" else "reject"
            branch = {"approve": "yes", "reject": "no", "request_information": "information", "expire": "timeout"}[decision]
            context["review_state"] = decision
        items.append({"node_id": node_id, "kind": kind, "branch": branch, "explanation": evidence})
        node_id = node["branches"].get(branch)
    return items
