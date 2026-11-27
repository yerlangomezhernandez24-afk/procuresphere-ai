from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Small = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
QueryText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=600)]
PolicyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Code = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9_-]{1,47}$")]
FieldName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_.\[\]-]{0,119}$")]
AgentName = Literal["document", "policy", "supplier", "reconciliation", "risk", "copilot", "spend"]
Intent = Literal["order", "request", "policy", "reconciliation", "supplier", "budget"]
RunState = Literal["QUEUED","RUNNING","WAITING_REVIEW","COMPLETED","FAILED","TIMED_OUT","CANCELLED","ABSTAINED"]
ToolName = Literal["get_document_passage","search_authorized_policies","get_reconciliation_result",
                   "compare_eligible_quotations","list_authorized_exceptions","get_purchase_order",
                   "get_purchase_request","get_budget_summary","get_supplier_profile","get_spend_summary"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Scope(Strict):
    resource_id: UUID | None = None
    query: QueryText = ""


class RunInput(Strict):
    agent: AgentName
    resource_id: UUID | None = None
    intent: Intent | None = None
    question: QueryText = ""

    @model_validator(mode="after")
    def check_scope(self):
        if (self.agent == "copilot") != (self.intent is not None):
            raise ValueError("El tipo de consulta corresponde al Copilot.")
        policy = self.agent == "policy" or self.intent == "policy"
        if (policy and not self.question) or (not policy and self.agent != "spend" and self.resource_id is None):
            raise ValueError("Indicá la consulta o el identificador del expediente.")
        if (policy or self.agent == "spend") and self.resource_id is not None:
            raise ValueError("Esta consulta se limita a la organización activa.")
        return self


class PassageInput(Strict):
    heading: Small
    body: PolicyText


class PolicyInput(Strict):
    revision: int = Field(ge=0, le=1000, strict=True)
    code: Code
    title: Small
    scope: Literal["INTERNAL","COMPLIANCE"] = "INTERNAL"
    valid_from: date
    valid_until: date | None = None
    original_document_id: UUID | None = None
    withdrawn: bool = False
    rule_key: Code | None = None
    rule_value: Small | None = None
    passages: list[PassageInput] = Field(min_length=1, max_length=25)

    @model_validator(mode="after")
    def check_ranges(self):
        if self.valid_until and self.valid_until < self.valid_from:
            raise ValueError("El vencimiento debe seguir a la fecha de inicio.")
        if (self.rule_key is None) != (self.rule_value is None):
            raise ValueError("Clave y valor de una regla declarada deben especificarse juntos.")
        return self


class Policy(Strict):
    id: UUID
    revision: int
    code: str
    title: str
    scope: str
    valid_from: date
    valid_until: date | None
    withdrawn: bool
    digest: str
    rule_key: str | None
    rule_value: str | None
    original_document_id: UUID | None
    created_at: datetime


class Citation(Strict):
    id: UUID
    kind: Literal["policy", "document", "invoice", "order", "rfq", "request", "budget", "supplier", "spend", "exceptions"]
    resource_id: UUID
    revision: int
    digest: str
    title: str
    passage: str
    page: int | None = None
    field: str | None = None


class Claim(Strict):
    name: str
    value: str
    citation_id: UUID
    unit: str | None = None
    currency: str | None = None


class Retrieval(Strict):
    state: Literal["EVIDENCE", "INSUFFICIENT", "EXPIRED", "CONFLICT"]
    evidence: list[Citation] = Field(max_length=5)
    facts: dict = Field(default_factory=dict)
    claims: list[Claim] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class ModelOutput(Strict):
    disposition: Literal["supported","abstain"]
    references: list[int] = Field(max_length=3)


class Capability(Strict):
    id: str
    level: Literal["DETERMINISTIC", "EVIDENCE", "GENERATIVE"]
    version: int
    title: str
    dependencies: list[str]
    state: str
    evaluation: str
    scope: str
    permissions: list[str]
    implementation: Literal["IMPLEMENTED"] = "IMPLEMENTED"
    evidence: str
    blocked_reason: str | None = None
    model: str | None = None
    last_result: str | None = None


class ModelBenchmark(Strict):
    state: str = "EVALUATION_INCOMPLETE"
    dataset: str | None = None
    dataset_hash: str | None = None
    rows: list[dict] = Field(default_factory=list)
    agent_results: list[dict] = Field(default_factory=list)
    limits: list[str] = Field(default_factory=list)


class AgentView(Strict):
    agent: AgentName
    title: str
    description: str
    version: int
    tools: list[str]
    permissions: list[str]
    requires_human: bool
    evaluation: str


class ToolView(Strict):
    name: ToolName
    description: str
    permission: str
    resource_required: bool
    version: int = 2
    authorized_agents: list[AgentName] = Field(default_factory=list)
    resource_kind: str
    timeout_ms: int
    max_references: int = 5
    argument_schema: dict
    result_schema: str = "Retrieval"
    expected_errors: list[str]
    read_only: bool = True


class RuntimeHealth(Strict):
    status: str
    model: str
    runtime_version: str | None
    digest: str | None
    latency_ms: int | None
    context: int
    checked_at: datetime | None = None
    gpu_bytes: int | None = None
    pending: int = 0


class RunView(Strict):
    id: UUID
    actor_id: UUID
    agent: AgentName
    agent_version: int
    resource_id: UUID | None
    intent: Intent | None
    correlation_id: UUID
    model: str | None
    model_digest: str | None
    latency_ms: int | None
    state: RunState
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    attempts: int


class RunEvent(Strict):
    id: int
    action: str
    actor_id: UUID | None
    service: str | None
    detail: dict
    occurred_at: datetime


class Output(Strict):
    outcome: str
    authority: Literal["DOMAIN", "EVIDENCE_ASSISTED"]
    facts: dict = Field(default_factory=dict)
    citations: list[Citation] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    origin: Literal["DOMAIN_SUMMARY", "GENERATION_VALIDATED", "GENERATION_REJECTED",
                    "INSUFFICIENT_EVIDENCE", "HUMAN_REVIEW_REQUIRED"] | None = None
    generator_references: list[int] = Field(default_factory=list)
    model_evaluation: str = "MODEL_EVALUATION_PENDING"


class Proposal(Strict):
    id: UUID
    run_id: UUID
    resource_id: UUID
    resource_version: int
    digest: str
    state: str
    version: int
    requester: UUID
    reviewer: UUID | None
    reason: str | None
    expires_at: datetime
    decided_at: datetime | None


class RunDetail(RunView):
    result: Output | None
    events: list[RunEvent]
    proposal: Proposal | None


class ReviewDecision(Strict):
    version: int = Field(ge=1, strict=True)
    state: Literal["APPROVED","REJECTED","CHANGES_REQUESTED"]
    reason: Notes


class DocumentCorrection(Strict):
    field: FieldName
    value: Notes


class DocumentDecision(Strict):
    document_version: int = Field(ge=1, strict=True)
    extraction_version: int = Field(ge=1, strict=True)
    state: Literal["CONFIRMED","RETURNED"]
    corrections: list[DocumentCorrection] = Field(default_factory=list,max_length=60)
    reason: Notes


class DocumentReview(Strict):
    id: UUID
    document_id: UUID
    document_version: int
    extraction_version: int
    digest: str
    state: str
    overrides: list[DocumentCorrection]
    reason: str
    created_at: datetime


class EvaluationView(Strict):
    id: UUID
    model: str
    model_digest: str
    agent: AgentName
    dataset_hash: str
    verdict: str
    metrics: dict
    created_at: datetime


class GrantInput(Strict):
    tool: ToolName
    scope: Scope


class GrantView(Strict):
    id: UUID
    token: str
    expires_at: datetime


class Empty(Strict):
    pass


class Page[T](Strict):
    items: list[T]
    next_offset: int | None
