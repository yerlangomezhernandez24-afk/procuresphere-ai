from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request

from ..enterprise.auth import DB, Principal
from ..enterprise.budgets import Limit, Offset
from ..enterprise.core import fail, one, rows, run
from ..sourcing.common import Key, paged, public
from ..workflows.contracts import Graph
from . import human
from .access import active_actor
from .compiler import catalog, compile_graph, simulate
from .contracts import (
    CatalogItem,
    Compilation,
    DecisionInput,
    Empty,
    Event,
    EventKind,
    Execution,
    ExecutionDetail,
    ExecutionState,
    Incident,
    Page,
    PublicationInput,
    RevisionInput,
    RunInput,
    RuntimeStatus,
    SimulationInput,
    SimulationStep,
    Task,
    TaskState,
    Version,
    VersionDetail,
)
from .runtime import cancel
from .store import (
    EXEC_COLUMNS,
    EXEC_JOIN,
    TASK_COLUMNS,
    TASK_JOIN,
    TERMINAL,
    change_publication,
    get_execution,
    list_versions,
    revision_graph,
    start,
    task_get,
    validate_revision,
)

router = APIRouter(prefix="/automation", tags=["Automatización"])


def enabled(request):
    return request.app.state.automation_enabled


def require_enabled(request):
    if not enabled(request):
        fail(409, "runtime_disabled", "Habilitá el runtime local con el script del proyecto.")


@router.get("/catalog")
def nodes(actor: Principal) -> list[CatalogItem]:
    actor.require("workflow.read")
    return catalog()


@router.get("/workflows/{workflow_id}/versions")
def versions(workflow_id: UUID, db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0) -> Page[Version]:
    actor.require("workflow.read")
    return list_versions(db, actor, workflow_id, limit, offset)


@router.get("/workflows/{workflow_id}/versions/{revision}")
def version(workflow_id: UUID, revision: int, db: DB, actor: Principal) -> VersionDetail:
    actor.require("workflow.read")
    return revision_graph(db, actor, workflow_id, revision)


@router.post("/workflows/{workflow_id}/compile")
def compile_saved(workflow_id: UUID, data: RevisionInput, db: DB, actor: Principal) -> Compilation:
    actor.require("workflow.write")
    return validate_revision(db, actor, workflow_id, data.revision)


@router.post("/workflows/{workflow_id}/publish")
def publish(workflow_id: UUID, data: PublicationInput, db: DB, actor: Principal) -> VersionDetail:
    actor = active_actor(db, actor.org_id, actor.user_id, actor.correlation)
    return change_publication(db, actor, workflow_id, data.revision, publish=True, event=data.event)


@router.post("/workflows/{workflow_id}/disable")
def disable(workflow_id: UUID, data: RevisionInput, db: DB, actor: Principal) -> VersionDetail:
    actor = active_actor(db, actor.org_id, actor.user_id, actor.correlation)
    return change_publication(db, actor, workflow_id, data.revision, publish=False)


@router.post("/workflows/{workflow_id}/simulate")
def simulate_saved(workflow_id: UUID, data: SimulationInput, db: DB, actor: Principal) -> list[SimulationStep]:
    actor.require("workflow.read")
    saved = revision_graph(db, actor, workflow_id, data.revision)
    validation, artifact = compile_graph(Graph.model_validate(saved["graph"]))
    if artifact is None:
        fail(422, "invalid_graph", "Corregí la revisión para poder simularla.", validation=validation.model_dump())
    return simulate(artifact, data)


@router.post("/executions", status_code=201)
def execute(data: RunInput, request: Request, db: DB, actor: Principal, idempotency_key: Key) -> Execution:
    require_enabled(request)
    actor = active_actor(db, actor.org_id, actor.user_id, actor.correlation)
    return start(db, actor, data.workflow_id, data.revision, data.invoice_id, request_key=idempotency_key)


@router.get("/executions")
def executions(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0, state: ExecutionState | None = None,
               workflow_id: UUID | None = None, invoice_id: UUID | None = None,
               q: Annotated[str, Query(max_length=100)] = "") -> Page[Execution]:
    actor.require("automation.read")
    query = f"""SELECT {EXEC_COLUMNS} {EXEC_JOIN} WHERE e.org_id=:org
       AND (CAST(:state AS text) IS NULL OR e.state=:state)
       AND (CAST(:workflow AS uuid) IS NULL OR e.workflow_id=:workflow)
       AND (CAST(:invoice AS uuid) IS NULL OR e.invoice_id=:invoice)
       AND (:search='' OR strpos(lower(r.name),lower(:search))>0 OR strpos(lower(i.invoice_number),lower(:search))>0)
       ORDER BY e.created_at DESC,e.id DESC LIMIT :lim OFFSET :off"""
    return paged(rows(db, query, org=actor.org_id, state=state, workflow=workflow_id, invoice=invoice_id,
                      search=q.strip(), lim=limit + 1, off=offset), limit, offset)


@router.get("/executions/{execution_id}")
def execution_detail(execution_id: UUID, db: DB, actor: Principal) -> ExecutionDetail:
    actor.require("automation.read")
    args = {"org": actor.org_id, "id": execution_id}
    info = get_execution(db, actor, execution_id)
    revision = revision_graph(db, actor, info["workflow_id"], info["revision"])
    steps = {row["node_id"]: row for row in rows(db, """SELECT node_id,state,attempts,COALESCE(output,effect) AS output,
        entered_at,ended_at FROM automation_steps WHERE org_id=:org AND execution_id=:id""", **args)}
    absent = "SKIPPED" if info["state"] in TERMINAL else "PENDING"
    result = {**info, "graph": revision["graph"], "artifact_digest": revision["digest"],
              "steps": [steps.get(node["id"], {"node_id": node["id"], "state": absent})
                        for node in revision["graph"]["nodes"]]}
    result["attempts"] = rows(db, """SELECT id,node_id,number,worker,state,error,started_at,ended_at
                 FROM automation_attempts WHERE org_id=:org AND execution_id=:id ORDER BY started_at,id""", **args)
    result["activity"] = rows(db, """SELECT id,correlation_id,causation_id,node_id,attempt_id,action,previous_state,
         new_state,actor_id,service,metadata,occurred_at FROM automation_activity
         WHERE org_id=:org AND execution_id=:id ORDER BY id""", **args)
    result["tasks"] = rows(db, f"""SELECT {TASK_COLUMNS} {TASK_JOIN} WHERE t.org_id=:org AND t.execution_id=:id
                         ORDER BY t.created_at,t.id""", **args)
    return public(result)


@router.post("/executions/{execution_id}/cancel")
def cancel_execution(execution_id: UUID, _data: Empty, db: DB, actor: Principal) -> Execution:
    actor.require("automation.read")
    actor = active_actor(db, actor.org_id, actor.user_id, actor.correlation)
    cancel(db, actor, execution_id)
    return get_execution(db, actor, execution_id)


@router.get("/tasks")
def tasks(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0, state: TaskState | None = None,
          priority: Literal["NORMAL", "HIGH"] | None = None, overdue: bool = False) -> Page[Task]:
    actor.require("automation.tasks")
    query = f"""SELECT {TASK_COLUMNS} {TASK_JOIN} WHERE t.org_id=:org
      AND (CAST(:state AS text) IS NULL OR t.state=:state)
      AND (CAST(:priority AS text) IS NULL OR t.priority=:priority)
      AND (NOT :overdue OR (t.state='OPEN' AND t.due_at<clock_timestamp()))
      ORDER BY t.due_at,t.id LIMIT :lim OFFSET :off"""
    return paged(rows(db, query, org=actor.org_id, state=state, priority=priority,
                      overdue=overdue, lim=limit + 1, off=offset), limit, offset)


@router.get("/tasks/{task_id}")
def task(task_id: UUID, db: DB, actor: Principal) -> Task:
    actor.require("automation.tasks")
    return task_get(db, actor, task_id)


@router.post("/tasks/{task_id}/claim")
def take(task_id: UUID, data: RevisionInput, request: Request, db: DB, actor: Principal) -> Task:
    require_enabled(request)
    return human.take(db, actor, task_id, data)


@router.post("/tasks/{task_id}/decision")
def decide(task_id: UUID, data: DecisionInput, request: Request, db: DB, actor: Principal, idempotency_key: Key) -> Task:
    require_enabled(request)
    return human.resolve(db, actor, task_id, data, idempotency_key)


@router.get("/events")
def events(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0, kind: EventKind | None = None) -> Page[Event]:
    actor.require("automation.read")
    query = """SELECT id,kind,subject_id,subject_version,correlation_id,causation_id,occurred_at,
        handled_at,disposition,attempts FROM automation_outbox WHERE org_id=:org
        AND (CAST(:kind AS text) IS NULL OR kind=:kind) ORDER BY occurred_at DESC,id DESC LIMIT :lim OFFSET :off"""
    return paged(rows(db, query, org=actor.org_id, kind=kind, lim=limit + 1, off=offset), limit, offset)


INCIDENT = """SELECT i.id,i.execution_id,e.correlation_id,r.name AS workflow_name,i.node_id,
              i.code,i.state,i.occurred_at,i.resolved_at
              FROM automation_incidents i JOIN automation_executions e ON e.org_id=i.org_id AND e.id=i.execution_id
              JOIN workflow_revisions r ON r.org_id=e.org_id AND r.workflow_id=e.workflow_id AND r.version=e.revision"""


def recommendation(item):
    message = {"database_transient": "Revisá la salud de PostgreSQL y el historial de intentos.",
               "invoice_changed": "Revisá la nueva versión del expediente antes de iniciar otro proceso.",
               "review_not_ready": "Comprobá la conciliación y los estados registrados en el expediente.",
               "inactive_workflow_actor": "Revisá la membresía vigente del iniciador y el historial de actividad."}
    return {**item, "recommendation": message.get(item["code"], "Revisá la evidencia del nodo y la configuración.")}


@router.get("/incidents")
def incidents(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0) -> Page[Incident]:
    actor.require("automation.read")
    records = rows(db, INCIDENT + " WHERE i.org_id=:org ORDER BY i.occurred_at DESC,i.id DESC LIMIT :lim OFFSET :off",
                   org=actor.org_id, lim=limit + 1, off=offset)
    return paged([recommendation(item) for item in records], limit, offset)


@router.get("/incidents/{incident_id}")
def incident(incident_id: UUID, db: DB, actor: Principal) -> Incident:
    actor.require("automation.read")
    result = one(db, INCIDENT + " WHERE i.org_id=:org AND i.id=:id", org=actor.org_id, id=incident_id)
    if result is None:
        fail(404, "incident_not_found", "No se encontró el incidente.")
    return recommendation(result)


@router.post("/incidents/{incident_id}/acknowledge")
def acknowledge(incident_id: UUID, _data: Empty, db: DB, actor: Principal) -> Incident:
    actor.require("automation.manage")
    result = incident(incident_id, db, actor)
    if result["state"] == "OPEN":
        run(db, """UPDATE automation_incidents SET state='ACKNOWLEDGED',resolved_at=clock_timestamp()
               WHERE org_id=:org AND id=:id AND state='OPEN'""", org=actor.org_id, id=incident_id)
    return incident(incident_id, db, actor)


@router.get("/status")
def status(request: Request, db: DB, actor: Principal) -> RuntimeStatus:
    actor.require("automation.read")
    counts = rows(db, "SELECT state,count(*) AS count FROM automation_executions WHERE org_id=:org GROUP BY state",
                  org=actor.org_id)
    stats = one(db, """SELECT
        (SELECT count(*) FROM automation_outbox WHERE org_id=:org AND handled_at IS NULL) AS pending_events,
        (SELECT min(occurred_at) FROM automation_outbox WHERE org_id=:org AND handled_at IS NULL) AS oldest_event,
        (SELECT count(*) FROM automation_tasks WHERE org_id=:org AND state='OPEN') AS open_tasks,
        (SELECT count(*) FROM automation_tasks WHERE org_id=:org AND state='OPEN' AND due_at<clock_timestamp())
            AS overdue_tasks,
        (SELECT count(*) FROM automation_incidents WHERE org_id=:org AND state='OPEN') AS open_incidents,
        (SELECT count(*) FROM automation_attempts WHERE org_id=:org AND number>1) AS retries,
        (SELECT max(heartbeat_at) FROM automation_workers) AS heartbeat
    """, org=actor.org_id)
    online = stats["heartbeat"] is not None and (datetime.now(UTC) - stats["heartbeat"]).total_seconds() < 12
    return {**{key: value for key, value in stats.items() if key != "heartbeat"}, "worker_online": online and enabled(request),
            "mode": "controlled_local" if enabled(request) else "design",
            "counts": {entry["state"]: entry["count"] for entry in counts}}
