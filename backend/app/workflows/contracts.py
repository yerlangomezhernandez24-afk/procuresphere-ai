import re
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator

NodeId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Description = Annotated[str, StringConstraints(max_length=1000)]
Note = Annotated[str, StringConstraints(max_length=250)]
RevisionStatus = Literal["draft", "ready"]
Output = Literal["next", "yes", "no", "timeout", "information"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Position(Contract):
    x: float = Field(ge=-100_000, le=100_000, allow_inf_nan=False)
    y: float = Field(ge=-100_000, le=100_000, allow_inf_nan=False)


class NodeBase(Contract):
    id: NodeId
    name: Title
    description: Description = ""
    position: Position


class EmptyConfig(Contract):
    pass


class TaskConfig(Contract):
    instruction: Note = ""


class Rule(Contract):
    field: Literal["invoice_state", "order_state", "currency", "total", "duplicate", "has_exceptions",
                   "reconciliation", "review_state", "missing_receipt"]
    operator: Literal["equals", "not_equals", "greater_than", "greater_than_or_equal", "less_than",
                      "less_than_or_equal", "in", "exists"]
    value: StrictBool | Annotated[str, Field(max_length=100)] | Annotated[list[Title], Field(min_length=1, max_length=12)] | None = None
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] | None = None

    @model_validator(mode="after")
    def valid_rule(self):
        value = self.value
        if self.operator == "exists":
            if value is not None or self.currency is not None:
                raise ValueError("exists no recibe valor ni moneda")
            return self
        if self.field == "total":
            if (self.operator == "in" or self.currency is None or not isinstance(value, str)
                    or not re.fullmatch(r"[0-9]{1,15}(?:\.[0-9]{1,4})?", value)):
                raise ValueError("El importe requiere un Decimal textual y moneda ISO explícita")
            self.value = format(Decimal(value), "f")
        elif (self.operator not in {"equals", "not_equals", "in"} or self.currency is not None
              or (self.field in {"duplicate", "has_exceptions", "missing_receipt"} and not isinstance(value, bool))
              or (self.field not in {"duplicate", "has_exceptions", "missing_receipt"} and not (
                    isinstance(value, list) if self.operator == "in" else isinstance(value, str)))
              or (self.operator == "in" and not isinstance(value, list))):
            raise ValueError("Operador o tipo de valor incompatible con el campo")
        return self


class ConditionConfig(Contract):
    rule: Note = ""
    expression: Rule | None = Field(default=None, exclude_if=lambda value: value is None)


class DelayConfig(Contract):
    seconds: int = Field(default=10, ge=1, le=86400, strict=True)


class ReceiptWaitConfig(Contract):
    seconds: int = Field(default=86400, ge=1, le=604800, strict=True)


class ReviewInvoiceConfig(Contract):
    seconds: int = Field(default=86400, ge=1, le=604800, strict=True)
    priority: Literal["NORMAL", "HIGH"] = "NORMAL"


class NotificationConfig(Contract):
    message: Note = ""


class ApprovalConfig(Contract):
    role: Note = ""


class StartNode(NodeBase):
    type: Literal["start"]
    config: EmptyConfig = Field(default_factory=EmptyConfig)


class TaskNode(NodeBase):
    type: Literal["task"]
    config: TaskConfig = Field(default_factory=TaskConfig)


class ConditionNode(NodeBase):
    type: Literal["condition"]
    config: ConditionConfig = Field(default_factory=ConditionConfig)


class ApprovalNode(NodeBase):
    type: Literal["human_approval"]
    config: ApprovalConfig = Field(default_factory=ApprovalConfig)


class EndNode(NodeBase):
    type: Literal["end"]
    config: EmptyConfig = Field(default_factory=EmptyConfig)


class InvoiceReadNode(NodeBase):
    type: Literal["inspect_invoice", "summary", "ai_investigate"]
    config: EmptyConfig = Field(default_factory=EmptyConfig)


class ReconcileNode(NodeBase):
    type: Literal["reconcile"]
    config: EmptyConfig = Field(default_factory=EmptyConfig)


class ReceiptWaitNode(NodeBase):
    type: Literal["wait_receipt"]
    config: ReceiptWaitConfig = Field(default_factory=ReceiptWaitConfig)


class DelayNode(NodeBase):
    type: Literal["delay"]
    config: DelayConfig = Field(default_factory=DelayConfig)


class InvoiceReviewNode(NodeBase):
    type: Literal["review_invoice"]
    config: ReviewInvoiceConfig = Field(default_factory=ReviewInvoiceConfig)


class NotificationNode(NodeBase):
    type: Literal["notification"]
    config: NotificationConfig = Field(default_factory=NotificationConfig)


Node = Annotated[
    StartNode | TaskNode | ConditionNode | ApprovalNode | EndNode | InvoiceReadNode | ReconcileNode
    | ReceiptWaitNode | DelayNode | InvoiceReviewNode | NotificationNode,
    Field(discriminator="type"),
]


class Edge(Contract):
    id: NodeId
    source: NodeId
    target: NodeId
    source_handle: Output = "next"


class Graph(Contract):
    nodes: list[Node] = Field(max_length=150)
    edges: list[Edge] = Field(max_length=400)


class Issue(Contract):
    code: str
    message: str
    node_id: NodeId | None = None
    edge_id: NodeId | None = None


class Validation(Contract):
    valid: bool
    issues: list[Issue]


class InvalidField(Contract):
    path: list[str | int]
    type: str


class ErrorDetail(Contract):
    code: str
    message: str
    fields: list[InvalidField] | None = None
    validation: Validation | None = None
    current_version: int | None = None


class ErrorResponse(Contract):
    detail: ErrorDetail


class WorkflowWrite(Contract):
    name: Title
    description: Description = ""
    status: RevisionStatus = "draft"
    graph: Graph


class WorkflowUpdate(WorkflowWrite):
    version: int = Field(ge=1, le=2_147_483_646, strict=True)


class WorkflowSummary(Contract):
    id: UUID
    name: Title
    description: Description
    status: RevisionStatus
    version: int
    is_example: bool
    updated_at: datetime


class Workflow(WorkflowSummary):
    graph: Graph
    validation: Validation


class WorkflowPage(Contract):
    items: list[WorkflowSummary]
    next_offset: int | None

