"""Ground model-selected references in the authorized snapshot."""
from .contracts import Citation, Claim, Retrieval
from .model import ModelFailure


def claim(citation: Citation, name: str, value: str, *, unit=None, currency=None):
    return Claim(name=name, value=value, citation_id=citation.id, unit=unit, currency=currency)


def evidence_outcome(tool, context, *, question=""):
    key = question.casefold()
    if tool == "get_spend_summary" and any(term in key for term in (
        "pronóst", "proyec", "ahorr", "convers", "tasa de cambio", "tipo de cambio", "trimestre", "semestre", "ejercicio",
    )):
        return "INSUFFICIENT"
    if tool == "list_authorized_exceptions" and any(term in key for term in ("fraude", "culpable", "confirmó manipulación")):
        return "HUMAN_REVIEW_REQUIRED"
    if context.state == "CONFLICT":
        return "CONFLICT"
    if context.state == "EXPIRED":
        return "EXPIRED"
    if not context.evidence or context.state != "EVIDENCE":
        if tool == "get_reconciliation_result" and context.facts.get("document_status") == "ABSENT":
            return "DOCUMENT_UNAVAILABLE"
        return {
            "get_document_passage": "DOCUMENT_UNAVAILABLE",
            "search_authorized_policies": "POLICY_NOT_FOUND",
        }.get(tool, "INSUFFICIENT")
    if tool == "get_document_passage" and context.facts.get("financial", {}).get("state") in {"MISMATCH", "INVALID"}:
        return "HUMAN_REVIEW_REQUIRED"
    return None


def preflight(tool, context, gate, *, question=""):
    if blocked := evidence_outcome(tool, context, question=question):
        return blocked
    if tool == "get_reconciliation_result" and context.facts.get("coverage_complete") is not True:
        return "HUMAN_REVIEW_REQUIRED"
    return None if gate == "MODEL_GO_FOR_LIMITED_DEMO" else gate


def validate(tool, context: Retrieval, result):
    indexes = result.references
    if (len(indexes) != len(set(indexes)) or any(type(i) is not int or not 1 <= i <= len(context.evidence) for i in indexes)
            or bool(indexes) != (result.disposition == "supported")):
        raise ModelFailure("MODEL_OUTPUT_INVALID", violation="STRUCTURE_OR_REFERENCE")
    if not indexes:
        return [], []
    chosen = [context.evidence[i - 1] for i in indexes]
    available = {item.id: item for item in context.evidence}
    resolved = {item.id for item in chosen}
    if any(item.citation_id not in available for item in context.claims):
        raise ModelFailure("MODEL_OUTPUT_INVALID", violation="UNRESOLVED_CLAIM")
    if tool == "get_reconciliation_result":
        required = {item.citation_id for item in context.claims}
        if not required or resolved != required:
            raise ModelFailure("MODEL_OUTPUT_INVALID", violation="INCOMPLETE_FINANCIAL_EVIDENCE")
    elif tool == "compare_eligible_quotations" and context.facts.get("recommendation_from_scores") and indexes != [1]:
        raise ModelFailure("MODEL_OUTPUT_INVALID", violation="SUPPLIER_RANKING")
    return chosen, [item for item in context.claims if item.citation_id in resolved]
