import hashlib
from uuid import uuid4

from fastapi import HTTPException

from ..automation.access import active_actor
from ..enterprise.core import fail, one, rows, run
from ..sourcing.common import packed, paged, public
from . import agents
from .contracts import Output
from .model import CONTEXT, MODEL

RUN_FIELDS = """id,actor_id,agent,agent_version,resource_id,intent,correlation_id,model,model_digest,latency_ms,
                state,error,created_at,started_at,finished_at,attempts"""
PROPOSAL_FIELDS = """id,run_id,resource_id,resource_version,digest,state,version,requester,reviewer,reason,
                      expires_at,decided_at"""
LEASE_SECONDS = 50
MAX_PENDING = 8
MAX_GLOBAL_PENDING = 16


def hash_key(key):
    return hashlib.sha256(key.encode()).hexdigest()


def event(db, org, identifier, action, *, actor=None, service=None, detail=None):
    run(db, """INSERT INTO ai_run_events(org_id,run_id,action,actor_id,service,detail)
               VALUES(:org,:id,:action,:actor,:service,CAST(:detail AS jsonb))""",
        org=org, id=identifier, action=action, actor=actor, service=service, detail=packed(detail or {}))


def enqueue(db, actor, data, *, key=None, workflow=None):
    actor.require("ai.use")
    record = data.model_dump()
    tool = agents.selected_tool(data.agent, data.intent)
    actor.require(agents.TOOLS[tool].permission)
    args = {**actor.bindings(), "correlation": actor.correlation, **record, "key": hash_key(key) if key else None}
    run(db, "SELECT pg_advisory_xact_lock(202611250501)")
    if workflow:
        prior = one(db, """SELECT id FROM ai_runs WHERE org_id=:org AND workflow_execution_id=:execution
                       AND workflow_node=:node""", org=actor.org_id, **workflow)
        if prior:
            return prior["id"]
    if key:
        previous = one(db, """SELECT id,agent,resource_id,intent,question FROM ai_runs WHERE org_id=:org
                                 AND actor_id=:actor AND request_key=:key""", **args)
        if previous:
            if any(previous[name] != value for name, value in record.items()):
                fail(409, "idempotency_conflict", "La clave corresponde a otro contexto de IA.")
            return previous["id"]
    agents.load_context(db, actor, record)
    lengths = one(db, """SELECT count(*) AS global_count,count(*) FILTER(WHERE org_id=:org) AS tenant_count
                        FROM ai_runs WHERE state IN ('QUEUED','RUNNING')""", org=actor.org_id)
    if lengths["global_count"] >= MAX_GLOBAL_PENDING or lengths["tenant_count"] >= MAX_PENDING:
        fail(429, "ai_queue_full", "La cola de IA alcanzó el límite local.")
    identifier = uuid4()
    run(db, """INSERT INTO ai_runs(org_id,id,actor_id,correlation_id,agent,resource_id,intent,question,
              workflow_execution_id,workflow_node,request_key,state,agent_version)
           VALUES(:org,:id,:actor,:correlation,:agent,:resource_id,:intent,:question,:execution,:node,:key,'QUEUED',:version)""",
        **args, id=identifier, version=agents.CONTRACT_VERSION, **(workflow or {"execution": None, "node": None}))
    event(db, actor.org_id, identifier, "run.queued", actor=actor.user_id,
          detail={"tool": tool, "workflow_execution": workflow["execution"] if workflow else None})
    return identifier


def get_run(db, actor, identifier, lock=False):
    actor.require("ai.use")
    record = one(db, """SELECT * FROM ai_runs WHERE org_id=:org AND id=:id
        AND (actor_id=:actor OR :operate OR EXISTS(SELECT 1 FROM ai_proposals p
             WHERE p.org_id=ai_runs.org_id AND p.run_id=ai_runs.id AND :review))"""
        + (" FOR UPDATE" if lock else ""), **actor.bindings(), id=identifier,
        operate=actor.has("ai.operate"), review=actor.has("ai.review"))
    if not record:
        fail(404, "ai_run_not_found", "No se encontró la ejecución de inteligencia.")
    actor.require(agents.TOOLS[agents.selected_tool(record["agent"], record["intent"])].permission)
    return record


def list_runs(db, actor, limit, offset, state):
    actor.require("ai.use")
    page = rows(db, f"""SELECT {RUN_FIELDS} FROM ai_runs WHERE org_id=:org AND (actor_id=:actor OR :operate)
                   AND (CAST(:state AS text) IS NULL OR state=:state)
                   ORDER BY created_at DESC,id DESC LIMIT :limit OFFSET :offset""",
                **actor.bindings(), operate=actor.has("ai.operate"), state=state, limit=limit+1, offset=offset)
    return paged(page, limit, offset)


def genuine_display(db, actor, record):
    if not record["result"]:
        return None
    result = Output.model_validate(record["result"])
    try:
        _, context = agents.load_context(db, actor, record)
    except HTTPException as exc:
        if exc.status_code not in {403, 404, 409, 410}:
            raise
        return Output(outcome="EVIDENCE_CHANGED", authority="DOMAIN")
    active = {value.id: value for value in context.evidence}
    if any(active.get(value.id) != value for value in result.citations) or any(
        item not in context.claims for item in result.claims
    ):
        return Output(outcome="EVIDENCE_CHANGED", authority="DOMAIN", model_evaluation=result.model_evaluation)
    if public(context.facts) != result.facts:
        return Output(outcome="EVIDENCE_CHANGED", authority="DOMAIN", model_evaluation=result.model_evaluation)
    return result


def run_detail(db, actor, identifier):
    record = get_run(db, actor, identifier)
    args = {"org": actor.org_id, "id": identifier}
    view = one(db, f"SELECT {RUN_FIELDS} FROM ai_runs WHERE org_id=:org AND id=:id", **args)
    events = rows(db, """SELECT id,action,actor_id,service,detail,occurred_at FROM ai_run_events
              WHERE org_id=:org AND run_id=:id ORDER BY id LIMIT 40""", **args)
    proposal = one(db, f"SELECT {PROPOSAL_FIELDS} FROM ai_proposals WHERE org_id=:org AND run_id=:id", **args)
    return {**view, "result": genuine_display(db, actor, record), "events": events, "proposal": proposal}


def claim(db, worker):
    run(db, "SELECT pg_advisory_xact_lock(202611250502)")
    run(db, """UPDATE ai_runs SET state='TIMED_OUT',error='LEASE_ATTEMPTS_EXHAUSTED',
          lease=NULL,lease_until=NULL,finished_at=clock_timestamp()
          WHERE state='RUNNING' AND lease_until<clock_timestamp() AND attempts>=2""")
    if one(db, "SELECT id FROM ai_runs WHERE state='RUNNING' AND lease_until>=clock_timestamp() LIMIT 1"):
        return None
    entry = one(db, """SELECT * FROM ai_runs WHERE state='QUEUED' OR
          (state='RUNNING' AND lease_until<clock_timestamp() AND attempts<2)
          ORDER BY created_at,id LIMIT 1 FOR UPDATE SKIP LOCKED""")
    if not entry:
        return None
    token = uuid4()
    args = {"org": entry["org_id"], "id": entry["id"]}
    run(db, """UPDATE ai_runs SET state='RUNNING',started_at=COALESCE(started_at,clock_timestamp()),
               attempts=attempts+1,lease=:token,lease_until=clock_timestamp()+make_interval(secs=>:seconds)
               WHERE org_id=:org AND id=:id""", **args, token=token, seconds=LEASE_SECONDS)
    event(db, **{"org": args["org"], "identifier": args["id"]}, action="run.started", service=worker,
          detail={"attempt": entry["attempts"]+1, "recovered": entry["state"]=="RUNNING"})
    return {**entry, "lease": token}


def lease_current(db, entry):
    return one(db, """SELECT id FROM ai_runs WHERE org_id=:org AND id=:id AND state='RUNNING'
                     AND lease=:token AND lease_until>clock_timestamp() FOR UPDATE""",
               org=entry["org_id"], id=entry["id"], token=entry["lease"]) is not None


def finish(db, entry, worker, state, *, error=None, output=None, inference=None, model_detail=None):
    if not lease_current(db, entry):
        return
    args = {"org": entry["org_id"], "id": entry["id"]}
    if state == "WAITING_REVIEW":
        resource_version = output.facts["invoice_version"]
        from .knowledge import digest
        run(db, """INSERT INTO ai_proposals(org_id,id,run_id,resource_id,resource_version,digest,state,requester)
            VALUES(:org,:pid,:id,:resource,:version,:digest,'OPEN',:actor) ON CONFLICT(org_id,run_id) DO NOTHING""",
            **args, pid=uuid4(), resource=entry["resource_id"], version=resource_version, actor=entry["actor_id"],
            digest=digest(output.facts))
    run(db, """UPDATE ai_runs SET state=:state,error=:error,result=CAST(:output AS jsonb),model=:model,
               model_digest=:digest,latency_ms=:latency,finished_at=clock_timestamp(),lease=NULL,lease_until=NULL
               WHERE org_id=:org AND id=:id""", **args, state=state, error=error,
        output=output.model_dump_json() if output else None, model=inference.model if inference else None,
        digest=inference.digest if inference else None, latency=inference.latency_ms if inference else None)
    event(db, entry["org_id"], entry["id"], "run.finished", service=worker,
          detail={**(model_detail or {}), "state": state, "error": error,
                  "origin": output.origin if output else None, "calls": inference.calls if inference else (model_detail or {}).get("calls", 0),
                  "first_error": inference.first_error if inference else None,
                  "generated_tokens": inference.generated_tokens if inference else None,
                  "load_ms": inference.load_ms if inference else None,
                  "latency_ms": inference.latency_ms if inference else None})


def cancel(db, actor, identifier):
    record = get_run(db, actor, identifier, lock=True)
    if record["actor_id"] != actor.user_id:
        actor.require("ai.operate")
    if record["state"] == "CANCELLED":
        return
    if record["state"] not in {"QUEUED", "RUNNING"}:
        fail(409, "ai_run_terminal", "Esta ejecución ya no admite cancelación.")
    run(db, """UPDATE ai_runs SET state='CANCELLED',lease=NULL,lease_until=NULL,finished_at=clock_timestamp()
               WHERE org_id=:org AND id=:id""", org=actor.org_id, id=identifier)
    event(db, actor.org_id, identifier, "run.cancelled", actor=actor.user_id)


def record_probe(db, status):
    run(db, """INSERT INTO ai_runtime_probes(id,status,model,runtime_version,digest,latency_ms,context,gpu_bytes)
           VALUES(1,:status,:model,:runtime_version,:digest,:latency_ms,:context,:gpu_bytes)
           ON CONFLICT(id) DO UPDATE SET status=excluded.status,model=excluded.model,runtime_version=excluded.runtime_version,
          digest=excluded.digest,latency_ms=excluded.latency_ms,context=excluded.context,gpu_bytes=excluded.gpu_bytes,
          checked_at=clock_timestamp()""", **status)


def health(db, enabled, organization):
    data = one(db, """SELECT status,model,runtime_version,digest,latency_ms,context,gpu_bytes,checked_at
                      FROM ai_runtime_probes WHERE id=1""")
    pending = run(db, "SELECT count(*) FROM ai_runs WHERE org_id=:org AND state IN ('QUEUED','RUNNING')",
                  org=organization).scalar_one()
    if not data or not enabled:
        return {"status": "AI_RUNTIME_UNAVAILABLE", "model": MODEL, "runtime_version": None,
                "digest": None, "latency_ms": None, "context": CONTEXT, "pending": pending}
    return {**data, "pending": pending}


def prune(db, worker):
    expired = rows(db, """SELECT r.org_id,r.id AS run_id FROM ai_runs r JOIN ai_proposals p
            ON p.org_id=r.org_id AND p.run_id=r.id WHERE p.state='OPEN' AND p.expires_at<=clock_timestamp()
            ORDER BY r.id LIMIT 20 FOR UPDATE OF r SKIP LOCKED""")
    for record in expired:
        updated = run(db, """UPDATE ai_proposals SET state='EXPIRED',version=version+1,decided_at=clock_timestamp()
                 WHERE org_id=:org_id AND run_id=:run_id AND state='OPEN'""", **record)
        if updated.rowcount:
            run(db, """UPDATE ai_runs SET state='COMPLETED' WHERE org_id=:org_id AND id=:run_id
                       AND state='WAITING_REVIEW'""", **record)
            event(db, record["org_id"], record["run_id"], "proposal.expired", service=worker)
    run(db, "DELETE FROM ai_mcp_grants WHERE expires_at<clock_timestamp()-interval '1 day'")
    run(db, """DELETE FROM ai_runs r WHERE r.finished_at<clock_timestamp()-interval '14 days'
          AND NOT EXISTS(SELECT 1 FROM ai_proposals p WHERE p.org_id=r.org_id AND p.run_id=r.id)
          AND r.workflow_execution_id IS NULL""")


def check_actor(db, entry):
    actor = active_actor(db, entry["org_id"], entry["actor_id"], entry["correlation_id"])
    actor.require("ai.use")
    return actor


def cancel_workflow_run(db, org, execution, source):
    cancelled = rows(db, """UPDATE ai_runs SET state='CANCELLED',lease=NULL,lease_until=NULL,
                           finished_at=clock_timestamp() WHERE org_id=:org AND workflow_execution_id=:execution
                           AND state IN ('QUEUED','RUNNING') RETURNING id""", org=org, execution=execution)
    for item in cancelled:
        event(db, org, item["id"], "run.cancelled", service=source)
