from uuid import uuid4

from ..enterprise.core import Actor, audit, fail, one, rows, run
from ..payables.invoices import invoice_row
from ..sourcing.common import packed, paged
from ..workflows.contracts import Graph
from .compiler import RUNTIME, compile_graph, digest
from .events import INVOICE_VALIDATED

TERMINAL = {"COMPLETED", "FAILED", "CANCELLED"}
MAX_ACTIVE = 64
ACTIVE = "state NOT IN ('COMPLETED','FAILED','CANCELLED')"
VERSION_COLUMNS = """r.version AS revision,r.name,r.saved_at,COALESCE(v.state,'DRAFT') AS state,
                     v.digest,v.runtime,v.event_type AS event,v.published_at"""
VERSION_JOIN = """FROM workflow_revisions r LEFT JOIN automation_versions v
                  ON r.org_id=v.org_id AND r.workflow_id=v.workflow_id AND r.version=v.revision"""
EXEC_COLUMNS = """e.id,e.workflow_id,e.revision,r.name AS workflow_name,e.invoice_id,i.invoice_number,
                  e.correlation_id,e.source_event,e.initiator_id,e.state,e.node_id,e.created_at,e.started_at,
                  e.finished_at,e.due_at"""
EXEC_JOIN = """FROM automation_executions e JOIN workflow_revisions r
                  ON r.org_id=e.org_id AND r.workflow_id=e.workflow_id AND r.version=e.revision
                JOIN ap_invoices i ON i.org_id=e.org_id AND i.id=e.invoice_id"""
TASK_COLUMNS = """t.id,t.execution_id,e.invoice_id,i.invoice_number,r.name AS workflow_name,t.node_id,t.state,
                  t.priority,t.version,t.invoice_version,t.match_id,t.due_at,t.claimed_by,t.decided_by,t.reason,
                  t.created_at,t.resolved_at"""
TASK_JOIN = """FROM automation_tasks t JOIN automation_executions e ON e.org_id=t.org_id AND e.id=t.execution_id
                JOIN ap_invoices i ON i.org_id=e.org_id AND i.id=e.invoice_id
                JOIN workflow_revisions r ON r.org_id=e.org_id AND r.workflow_id=e.workflow_id AND r.version=e.revision"""


def head(db, actor, workflow, *, lock=False):
    result = one(db, "SELECT head_version,is_example FROM workflows WHERE org_id=:org AND id=:id"
                 + (" FOR UPDATE" if lock else ""), org=actor.org_id, id=workflow)
    if result is None:
        fail(404, "workflow_not_found", "No se encontró el workflow.")
    return result


def revision_graph(db, actor, workflow, revision):
    result = one(db, f"""SELECT {VERSION_COLUMNS},r.graph_json AS graph {VERSION_JOIN}
                         WHERE r.org_id=:org AND r.workflow_id=:id AND r.version=:revision""",
                 org=actor.org_id, id=workflow, revision=revision)
    if result is None:
        fail(404, "revision_not_found", "No se encontró la revisión.")
    return result


def list_versions(db, actor, workflow, limit, offset):
    head(db, actor, workflow)
    return paged(rows(db, f"""SELECT {VERSION_COLUMNS} {VERSION_JOIN}
        WHERE r.org_id=:org AND r.workflow_id=:id ORDER BY r.version DESC LIMIT :limit OFFSET :offset""",
        org=actor.org_id, id=workflow, limit=limit + 1, offset=offset), limit, offset)


def validate_revision(db, actor, workflow, revision):
    record = head(db, actor, workflow, lock=True)
    if record["is_example"]:
        fail(409, "design_example", "Creá un workflow nuevo para publicar un ejemplo.")
    if record["head_version"] != revision:
        fail(409, "version_conflict", "Guardá y validá la última revisión antes de publicarla.",
             current_version=record["head_version"])
    graph = Graph.model_validate(revision_graph(db, actor, workflow, revision)["graph"])
    validation, artifact = compile_graph(graph)
    fingerprint = digest(artifact) if artifact else None
    if artifact:
        result = run(db, """
            INSERT INTO automation_versions(org_id,workflow_id,revision,state,artifact,digest,runtime,validated_by)
            VALUES (:org,:id,:revision,'VALIDATED',CAST(:artifact AS jsonb),:digest,:runtime,:actor)
            ON CONFLICT (org_id,workflow_id,revision) DO NOTHING
        """, **actor.bindings(), id=workflow, revision=revision, artifact=packed(artifact), digest=fingerprint,
            runtime=RUNTIME)
        if result.rowcount:
            audit(db, actor, "automation.validated", "workflow", workflow, "DRAFT", "VALIDATED",
                  metadata={"revision": revision, "digest": fingerprint, "runtime": RUNTIME})
    return {"validation": validation, "digest": fingerprint, "runtime": RUNTIME}


def org_lock(db, org, operation):
    run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:name,0))", name=f"automation:{org}:{operation}")


def change_publication(db, actor, workflow, revision, *, publish, event=None):
    actor.require("automation.publish")
    info = head(db, actor, workflow, lock=True)
    if info["is_example"]:
        fail(409, "design_example", "Los ejemplos históricos se mantienen como diseño.")
    org_lock(db, actor.org_id, "publication")
    args = {**actor.bindings(), "id": workflow, "revision": revision}
    version = one(db, """SELECT state,event_type,runtime,artifact,digest FROM automation_versions
        WHERE org_id=:org AND workflow_id=:id AND revision=:revision FOR UPDATE""", **args)
    if not version:
        fail(409, "revision_not_validated", "Validá la revisión guardada.")
    target = "PUBLISHED" if publish else "DISABLED"
    if version["state"] == target and (not publish or version["event_type"] == event):
        return revision_graph(db, actor, workflow, revision)
    if publish:
        if info["head_version"] != revision:
            fail(409, "version_conflict", "Publicá la última revisión guardada.", current_version=info["head_version"])
        if version["state"] != "VALIDATED" or version["runtime"] != RUNTIME or digest(version["artifact"]) != version["digest"]:
            fail(409, "version_not_publishable", "Esta revisión no admite publicación. Guardá una nueva revisión.")
        if event and one(db, """SELECT workflow_id FROM automation_versions
            WHERE org_id=:org AND workflow_id<>:id AND event_type=:event AND state='PUBLISHED'""", **args, event=event):
            fail(409, "event_already_configured", "La organización ya tiene un workflow publicado para este evento.")
        run(db, """UPDATE automation_versions SET state='RETIRED',ended_at=clock_timestamp()
                   WHERE org_id=:org AND workflow_id=:id AND state='PUBLISHED'""", **args)
        run(db, """UPDATE automation_versions SET state='PUBLISHED',event_type=:event,published_by=:actor,
                   published_at=clock_timestamp() WHERE org_id=:org AND workflow_id=:id AND revision=:revision""",
            **args, event=event)
    else:
        if version["state"] != "PUBLISHED":
            fail(409, "version_not_active", "Solo se puede deshabilitar una publicación activa.")
        run(db, """UPDATE automation_versions SET state='DISABLED',ended_at=clock_timestamp()
                   WHERE org_id=:org AND workflow_id=:id AND revision=:revision""", **args)
    audit(db, actor, "automation." + ("published" if publish else "disabled"), "workflow", workflow,
          version["state"], target, metadata={"revision": revision, "event": event, "digest": version["digest"]})
    return revision_graph(db, actor, workflow, revision)


def ref(execution):
    return {"org": execution["org_id"], "id": execution["id"], "node": execution["node_id"]}


def record(db, execution, action, *, state=None, actor=None, service=None, attempt=None, cause=None, metadata=None):
    run(db, """
        INSERT INTO automation_activity(org_id,execution_id,correlation_id,causation_id,node_id,attempt_id,
                                        action,previous_state,new_state,actor_id,service,metadata)
        VALUES (:org,:id,:correlation,:cause,:node,:attempt,:action,:previous,:state,:actor,:service,CAST(:metadata AS jsonb))
    """, **ref(execution), correlation=execution["correlation_id"], cause=cause, attempt=attempt,
        action=action, previous=execution["state"], state=state, actor=actor, service=service,
        metadata=packed(metadata or {}))


def get_execution(db, actor, identifier):
    result = one(db, f"SELECT {EXEC_COLUMNS} {EXEC_JOIN} WHERE e.org_id=:org AND e.id=:id",
                 org=actor.org_id, id=identifier)
    if result is None:
        fail(404, "execution_not_found", "No se encontró la ejecución.")
    return dict(result)


def execution_locked(db, org, identifier):
    result = one(db, "SELECT * FROM automation_executions WHERE org_id=:org AND id=:id FOR UPDATE",
                 org=org, id=identifier)
    if not result:
        fail(404, "execution_not_found", "No se encontró la ejecución.")
    return dict(result)


def version_for_execution(db, execution):
    result = one(db, """SELECT artifact,digest,runtime FROM automation_versions
                       WHERE org_id=:org AND workflow_id=:workflow AND revision=:revision""",
                 **ref(execution), workflow=execution["workflow_id"], revision=execution["revision"])
    if not result or result["runtime"] != RUNTIME or digest(result["artifact"]) != result["digest"]:
        fail(409, "artifact_incompatible", "El artefacto no coincide con el contrato del runtime.")
    return result


def start(db, actor: Actor, workflow, revision, invoice_id, *, request_key=None, event=None):
    actor.require("automation.start")
    org_lock(db, actor.org_id, "start")
    args = {**actor.bindings(), "workflow": workflow, "revision": revision, "invoice": invoice_id}
    if request_key:
        prior = one(db, """SELECT id,workflow_id,revision,invoice_id FROM automation_executions
           WHERE org_id=:org AND initiator_id=:actor AND request_key=:key""", **args, key=request_key)
        if prior:
            if (prior["workflow_id"], prior["revision"], prior["invoice_id"]) != (workflow, revision, invoice_id):
                fail(409, "idempotency_conflict", "La clave ya se usó con otro expediente o revisión.")
            return get_execution(db, actor, prior["id"])
    if event and one(db, """SELECT id FROM automation_executions
                            WHERE org_id=:org AND workflow_id=:workflow AND source_event=:event""",
                     **args, event=event["id"]):
        return None
    version = one(db, """SELECT artifact,digest,runtime,state,published_at,ended_at,event_type FROM automation_versions
                         WHERE org_id=:org AND workflow_id=:workflow AND revision=:revision FOR SHARE""", **args)
    eligible = version and version["runtime"] == RUNTIME and digest(version["artifact"]) == version["digest"]
    if event:
        eligible = (eligible and version["state"] == "PUBLISHED"
                    and version["published_at"] <= event["occurred_at"] and version["event_type"] == INVOICE_VALIDATED)
    else:
        eligible = eligible and version["state"] == "PUBLISHED"
    if not eligible:
        fail(409, "version_not_active", "Usá una revisión publicada y compatible.")
    invoice = invoice_row(db, actor, invoice_id)
    if invoice["status"] not in {"VALIDATED", "REVIEW_PENDING", "EXCEPTION_REQUIRED"}:
        fail(409, "invoice_not_executable", "La factura no está en una etapa apta para automatización.")
    if event and (invoice["status"] != "VALIDATED" or event["subject_version"] != invoice["version"]):
        return None
    if one(db, f"SELECT id FROM automation_executions WHERE org_id=:org AND invoice_id=:invoice AND {ACTIVE}", **args):
        if event:
            return None
        fail(409, "invoice_execution_active", "La factura ya tiene una ejecución activa.")
    count = run(db, f"SELECT count(*) FROM automation_executions WHERE org_id=:org AND {ACTIVE}", **args).scalar_one()
    if count >= MAX_ACTIVE:
        fail(409, "runtime_capacity", "La organización alcanzó el máximo de ejecuciones activas.")
    identifier = uuid4()
    queued = one(db, """
        INSERT INTO automation_executions(org_id,id,workflow_id,revision,invoice_id,initiator_id,correlation_id,
                                          source_event,request_key,state,node_id,invoice_revision)
        VALUES (:org,:id,:workflow,:revision,:invoice,:actor,:correlation,:event,:key,'QUEUED',:node,:invoice_revision)
        RETURNING *
    """, **args, id=identifier, correlation=actor.correlation, event=event["id"] if event else None,
        key=request_key, node=version["artifact"]["start"], invoice_revision=invoice["content_version"])
    record(db, queued, "execution.queued", state="QUEUED", actor=actor.user_id,
           service="event-dispatcher" if event else None, cause=event["id"] if event else None,
           metadata={"workflow_id": workflow, "version": revision, "artifact": version["digest"]})
    return get_execution(db, actor, identifier)


def task_get(db, actor, identifier):
    result = one(db, f"SELECT {TASK_COLUMNS} {TASK_JOIN} WHERE t.org_id=:org AND t.id=:id",
                 org=actor.org_id, id=identifier)
    if result is None:
        fail(404, "task_not_found", "No se encontró la tarea.")
    return dict(result)
