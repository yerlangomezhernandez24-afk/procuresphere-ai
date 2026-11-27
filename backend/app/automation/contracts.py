from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from ..workflows.contracts import Graph, Validation

Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
EventKind = Literal["InvoiceValidated", "GoodsReceiptRecorded"]
ExecutionState = Literal["QUEUED", "RUNNING", "WAITING_FOR_HUMAN", "WAITING_FOR_EVENT", "WAITING_FOR_TIMER",
                         "WAITING_FOR_AI", "RETRY_SCHEDULED", "COMPLETED", "FAILED", "CANCELLED"]
VersionState = Literal["DRAFT", "VALIDATED", "PUBLISHED", "RETIRED", "DISABLED"]
TaskState = Literal["OPEN", "APPROVED", "REJECTED", "INFORMATION_REQUESTED", "EXPIRED", "CANCELLED"]
Decision = Literal["approve", "reject", "request_information"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Empty(Contract):
    pass


class RevisionInput(Contract):
    revision: int = Field(ge=1, le=2_147_483_646, strict=True)


class PublicationInput(RevisionInput):
    event: Literal["InvoiceValidated"] | None = None


class RunInput(Contract):
    workflow_id: UUID
    revision: int = Field(ge=1, le=2_147_483_646, strict=True)
    invoice_id: UUID


class SimulationInput(RevisionInput):
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] = "USD"
    total: Annotated[str, StringConstraints(pattern=r"^[0-9]{1,15}(?:\.[0-9]{1,4})?$")] = "100.00"
    invoice_state: Literal["VALIDATED", "REVIEW_PENDING", "EXCEPTION_REQUIRED"] = "VALIDATED"
    order_state: Literal["ISSUED", "PARTIALLY_RECEIVED", "FULLY_RECEIVED", "CLOSED"] = "FULLY_RECEIVED"
    duplicate: bool = False
    outcome: Literal["MATCHED", "MATCHED_WITH_TOLERANCE", "PARTIAL_MATCH", "EXCEPTION_REQUIRED", "BLOCKED"] = "MATCHED"
    receipts: bool = True
    decision: Decision | Literal["expire"] = "approve"


class TaskCommand(RevisionInput):
    reason: Notes


class DecisionInput(TaskCommand):
    decision: Decision


class NamedId(Contract):
    id: UUID


class CatalogItem(Contract):
    kind: str
    name: str
    category: str
    description: str
    version: int
    config: dict
    inputs: list[str]
    outputs: list[str]
    permissions: list[str]
    simulation: bool
    attempts: int
    effect: str


class Version(Contract):
    revision: int
    name: str
    state: VersionState
    saved_at: datetime
    digest: str | None
    runtime: int | None
    event: str | None
    published_at: datetime | None


class VersionDetail(Version):
    graph: Graph


class Compilation(Contract):
    validation: Validation
    digest: str | None
    runtime: int


class SimulationStep(Contract):
    node_id: str
    kind: str
    branch: str | None
    explanation: dict


class Execution(Contract):
    id: UUID
    workflow_id: UUID
    revision: int
    workflow_name: str
    invoice_id: UUID
    invoice_number: str
    correlation_id: UUID
    source_event: UUID | None
    initiator_id: UUID
    state: ExecutionState
    node_id: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    due_at: datetime


class Step(Contract):
    node_id: str
    state: Literal["PENDING", "READY", "RUNNING", "SUCCEEDED", "FAILED", "WAITING", "SKIPPED", "CANCELLED"]
    attempts: int = 0
    output: dict | None = None
    entered_at: datetime | None = None
    ended_at: datetime | None = None


class Attempt(Contract):
    id: UUID
    node_id: str
    number: int
    worker: str
    state: str
    error: str | None
    started_at: datetime
    ended_at: datetime | None


class Activity(Contract):
    id: int
    correlation_id: UUID
    causation_id: UUID | None
    node_id: str | None
    attempt_id: UUID | None
    action: str
    previous_state: str | None
    new_state: str | None
    actor_id: UUID | None
    service: str | None
    metadata: dict
    occurred_at: datetime


class Task(Contract):
    id: UUID
    execution_id: UUID
    invoice_id: UUID
    invoice_number: str
    workflow_name: str
    node_id: str
    state: TaskState
    priority: Literal["NORMAL", "HIGH"]
    version: int
    invoice_version: int
    match_id: UUID
    due_at: datetime
    claimed_by: UUID | None
    decided_by: UUID | None
    reason: str | None
    created_at: datetime
    resolved_at: datetime | None


class ExecutionDetail(Execution):
    graph: Graph
    artifact_digest: str
    steps: list[Step]
    attempts: list[Attempt]
    activity: list[Activity]
    tasks: list[Task]


class Event(Contract):
    id: UUID
    kind: EventKind
    subject_id: UUID
    subject_version: int
    correlation_id: UUID
    causation_id: UUID | None
    occurred_at: datetime
    handled_at: datetime | None
    disposition: str | None
    attempts: int


class Incident(Contract):
    id: UUID
    execution_id: UUID
    correlation_id: UUID
    workflow_name: str
    node_id: str
    code: str
    state: str
    recommendation: str
    occurred_at: datetime
    resolved_at: datetime | None


class Page[T](Contract):
    items: list[T]
    next_offset: int | None


class RuntimeStatus(Contract):
    mode: Literal["design", "controlled_local"]
    worker_online: bool
    counts: dict[str, int]
    pending_events: int
    oldest_event: datetime | None
    open_tasks: int
    overdue_tasks: int
    open_incidents: int
    retries: int
