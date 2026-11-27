from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy.exc import DBAPIError

from ..enterprise.core import fail, one, rows, run
from ..intelligence import store as ai_store
from ..intelligence.capabilities import GENERATION_BLOCKED
from ..intelligence.contracts import Scope
from ..intelligence.tools import invoke
from ..payables import invoices, matching
from ..sourcing.common import Command, packed
from .access import active_actor
from .compiler import condition
from .events import INVOICE_VALIDATED, RECEIPT_RECORDED
from .store import (
    ACTIVE,
    TERMINAL,
    execution_locked,
    record,
    ref,
    start,
    version_for_execution,
)

TTL_SECONDS = 30
MAX_ATTEMPTS = 3
RECEIPT_CODES = {"QUANTITY_MISMATCH", "MISSING_RECEIPT"}
TRANSIENT_CODES = {"40001", "40P01", "55P03", "57014", "08000", "08003", "08006", "57P01"}


def step_get(db, execution):
    return one(db, """SELECT * FROM automation_steps WHERE org_id=:org AND execution_id=:id AND node_id=:node""",
               **ref(execution))


def step_state(db, execution, state, *, output=None):
    run(db, """UPDATE automation_steps SET state=:state,output=CAST(:output AS jsonb),
           ended_at=CASE WHEN :state IN ('SUCCEEDED','FAILED','CANCELLED') THEN clock_timestamp() ELSE NULL END
           WHERE org_id=:org AND execution_id=:id AND node_id=:node""",
        **ref(execution), state=state, output=packed(output) if output is not None else None)


def transition(db, execution, state, action, *, worker=None, actor=None, attempt=None, branch=None,
               next_node=None, result=None, seconds=0, subject=None, version=None, event=None):
    run(db, """UPDATE automation_executions SET state=:state,node_id=COALESCE(:target,node_id),
         due_at=clock_timestamp()+make_interval(secs => :seconds),lease_token=NULL,lease_until=NULL,
         wait_subject=:subject,wait_version=:version,wait_event=COALESCE(:event,wait_event),
         context=CASE WHEN CAST(:result AS jsonb) IS NULL THEN context ELSE context || CAST(:result AS jsonb) END,
         finished_at=CASE WHEN :terminal THEN clock_timestamp() ELSE NULL END
         WHERE org_id=:org AND id=:id""", **ref(execution), state=state, target=next_node, seconds=seconds,
        subject=subject, version=version, result=packed(result) if result else None, event=event,
        terminal=state in TERMINAL)
    detail = dict(result or {})
    if branch:
        detail["branch"] = branch
    record(db, execution, action, state=state, actor=actor, service=worker, attempt=attempt, cause=event, metadata=detail)


def advance(db, execution, node, branch, *, worker=None, actor=None, attempt=None, result=None, event=None):
    target = node["branches"].get(branch)
    step_state(db, execution, "SUCCEEDED", output={**(result or {}), "branch": branch})
    transition(db, execution, "QUEUED" if target else "COMPLETED",
               "node.completed" if target else "execution.completed", worker=worker, actor=actor,
               attempt=attempt, branch=branch, next_node=target, result=result, event=event)


def close_open_task(db, execution, state):
    run(db, """UPDATE automation_tasks SET state=:state,version=version+1,resolved_at=clock_timestamp()
           WHERE org_id=:org AND execution_id=:id AND state='OPEN'""", **ref(execution), state=state)


def incident(db, execution, worker, code, attempt=None):
    step_state(db, execution, "FAILED", output={"code": code})
    close_open_task(db, execution, "CANCELLED")
    run(db, """INSERT INTO automation_incidents(org_id,id,execution_id,node_id,code)
           VALUES (:org,:incident,:id,:node,:code) ON CONFLICT(org_id,execution_id,node_id) DO NOTHING""",
        **ref(execution), incident=uuid4(), code=code)
    transition(db, execution, "FAILED", "execution.failed", worker=worker, attempt=attempt, result={"code": code})


def pending_receipt(db, execution):
    return one(db, """SELECT id,subject_version FROM automation_outbox
        WHERE org_id=:org AND kind=:kind AND subject_id=:subject AND subject_version>:version
            AND occurred_at <= :due AND occurred_at <= :deadline
        ORDER BY subject_version,id LIMIT 1""", **ref(execution), kind=RECEIPT_RECORDED,
        subject=execution["wait_subject"], version=execution["wait_version"],
        due=execution["due_at"], deadline=execution["deadline_at"])


def scheduled_resume(db, execution, node, worker):
    state = execution["state"]
    if state == "WAITING_FOR_TIMER":
        advance(db, execution, node, "next", worker=worker, result={"timer": "elapsed"})
    elif state == "WAITING_FOR_HUMAN":
        close_open_task(db, execution, "EXPIRED")
        advance(db, execution, node, "timeout", worker=worker, result={"review_state": "EXPIRED"})
    elif state == "WAITING_FOR_AI":
        ai_store.cancel_workflow_run(db, execution["org_id"], execution["id"], worker)
        advance(db, execution, node, "no", worker=worker, result={"ai_state": GENERATION_BLOCKED})
    else:
        event = pending_receipt(db, execution)
        advance(db, execution, node, "next" if event else "timeout", worker=worker,
                result={"receipt_version": event["subject_version"]} if event else {"receipt_wait": "EXPIRED"},
                event=event["id"] if event else None)


def claim(db, worker, *, lease_seconds=TTL_SECONDS):
    execution = one(db, f"""
        SELECT e.*,clock_timestamp() AS current_time FROM automation_executions e WHERE e.{ACTIVE}
        AND ((lease_until IS NOT NULL AND lease_until<=clock_timestamp())
          OR (lease_until IS NULL AND (
                 due_at<=clock_timestamp() OR deadline_at<=clock_timestamp()
                 OR (state='WAITING_FOR_EVENT' AND EXISTS (
                       SELECT 1 FROM automation_outbox o WHERE o.org_id=e.org_id AND o.kind=:kind
                         AND o.subject_id=e.wait_subject AND o.subject_version>e.wait_version
                         AND o.occurred_at<=e.due_at AND o.occurred_at<=e.deadline_at))
                 OR state='WAITING_FOR_AI'))) 
        ORDER BY due_at,id LIMIT 1 FOR UPDATE OF e SKIP LOCKED
    """, kind=RECEIPT_RECORDED)
    if not execution:
        return None
    execution = dict(execution)
    run(db, """INSERT INTO automation_steps(org_id,execution_id,node_id,state)
            VALUES(:org,:id,:node,'READY') ON CONFLICT DO NOTHING""", **ref(execution))
    current = step_get(db, execution)
    now = execution["current_time"]
    if execution["lease_token"]:
        run(db, """UPDATE automation_attempts SET state='ABANDONED',ended_at=clock_timestamp(),error='lease_expired'
            WHERE org_id=:org AND execution_id=:id AND node_id=:node AND state='RUNNING'""", **ref(execution))
        record(db, execution, "attempt.lease_expired", service=worker, attempt=execution["lease_token"])
    if now >= execution["deadline_at"]:
        incident(db, execution, worker, "execution_deadline")
        return ()
    try:
        if execution["state"].startswith("WAITING_"):
            active_actor(db, execution["org_id"], execution["initiator_id"], execution["correlation_id"], delegated=True)
            artifact = version_for_execution(db, execution)["artifact"]
            scheduled_resume(db, execution, artifact["nodes"][execution["node_id"]], worker)
            return ()
    except HTTPException as exc:
        incident(db, execution, worker, exc.detail["code"])
        return ()
    if current["attempts"] >= MAX_ATTEMPTS:
        if current["effect"] is not None:
            try:
                artifact = version_for_execution(db, execution)["artifact"]
                advance(db, execution, artifact["nodes"][execution["node_id"]], "next", worker=worker,
                        result=current["effect"])
            except HTTPException as exc:
                incident(db, execution, worker, exc.detail["code"])
        else:
            incident(db, execution, worker, "attempt_limit")
        return ()
    attempt = uuid4()
    number = current["attempts"] + 1
    run(db, """UPDATE automation_executions SET state='RUNNING',started_at=COALESCE(started_at,clock_timestamp()),
       lease_token=:attempt,lease_until=clock_timestamp()+make_interval(secs => :seconds)
       WHERE org_id=:org AND id=:id""", **ref(execution), attempt=attempt, seconds=lease_seconds)
    run(db, """UPDATE automation_steps SET state='RUNNING',attempts=:number
        WHERE org_id=:org AND execution_id=:id AND node_id=:node""", **ref(execution), number=number)
    run(db, """INSERT INTO automation_attempts(org_id,execution_id,node_id,number,id,worker,state)
             VALUES(:org,:id,:node,:number,:attempt,:worker,'RUNNING')""", **ref(execution),
        number=number, attempt=attempt, worker=worker)
    record(db, execution, "attempt.started", state="RUNNING", service=worker, attempt=attempt,
           metadata={"number": number})
    return execution["org_id"], execution["id"], attempt


def fenced(db, ticket):
    org, identifier, token = ticket
    execution = execution_locked(db, org, identifier)
    if (execution["state"] != "RUNNING" or execution["lease_token"] != token
            or execution["lease_until"] <= run(db, "SELECT clock_timestamp()").scalar_one()):
        return None
    return execution


def close_attempt(db, execution, token, *, state="SUCCEEDED", error=None):
    run(db, """UPDATE automation_attempts SET state=:state,error=:error,ended_at=clock_timestamp()
      WHERE org_id=:org AND execution_id=:id AND node_id=:node AND id=:token AND state='RUNNING'""",
      **ref(execution), token=token, state=state, error=error)


def current_invoice(db, actor, execution, *, lock=False):
    invoice = (invoices.locked_invoice(db, actor, execution["invoice_id"])[0] if lock
               else invoices.invoice_row(db, actor, execution["invoice_id"]))
    if invoice["content_version"] != execution["invoice_revision"]:
        fail(409, "invoice_changed", "La factura cambió durante la ejecución. Validá el expediente y volvé a iniciar.")
    return invoice


def invoice_fields(db, actor, invoice):
    order = one(db, "SELECT state FROM purchase_orders WHERE org_id=:org AND id=:id",
                org=actor.org_id, id=invoice["order_id"])
    cases = rows(db, """SELECT code FROM ap_exceptions WHERE org_id=:org AND invoice_id=:id
          AND (state<>'RESOLVED' OR evidence->>'duplicate_confirmed'='true') LIMIT 100""",
                 org=actor.org_id, id=invoice["id"])
    duplicate = any("DUPLICATE" in row["code"] for row in cases) or any(
        entry["case_state"] != "RESOLVED" for entry in matching.duplicate_candidates(db, actor, invoice))
    matched = invoices.read_match(db, actor, invoice)
    codes = {entry["code"] for entry in matched["result"]["issues"]} if matched else set()
    return {"invoice_state": invoice["status"], "currency": invoice["currency"], "total": invoice["total"],
            "order_state": order["state"], "duplicate": duplicate, "has_exceptions": bool(cases),
            "reconciliation": matched["status"] if matched else None, "missing_receipt": bool(codes & RECEIPT_CODES)}


def apply_node(db, ticket, worker):
    execution = fenced(db, ticket)
    if not execution:
        return False
    token = ticket[2]
    node = version_for_execution(db, execution)["artifact"]["nodes"][execution["node_id"]]
    kind, config = node["kind"], node["config"]
    stored = step_get(db, execution)["effect"]
    if kind == "reconcile" and stored is not None:
        close_attempt(db, execution, token)
        advance(db, execution, node, "next", worker=worker, attempt=token, result=stored)
        return False
    actor = active_actor(db, execution["org_id"], execution["initiator_id"], execution["correlation_id"], delegated=True)
    invoice = current_invoice(db, actor, execution, lock=kind in {"reconcile", "review_invoice"})
    evidence = {}
    branch = "next"
    wait = {}
    if kind == "reconcile":
        mutation = matching.match(invoice["id"], Command(version=invoice["version"]), db, actor,
                                  f"workflow:{execution['id']}:{execution['node_id']}")
        latest = invoices.read_match(db, actor, invoices.invoice_row(db, actor, invoice["id"]))
        output = {"match_id": latest["id"], "order_id": invoice["order_id"], "order_version": latest["order_version"],
                  "reconciliation": latest["status"], "invoice_state": mutation.state, "invoice_version": mutation.version,
                  "policy_version": latest["policy_version"],
                  "issue_codes": sorted({entry["code"] for entry in latest["result"]["issues"]})}
        run(db, """UPDATE automation_steps SET effect=CAST(:output AS jsonb)
            WHERE org_id=:org AND execution_id=:id AND node_id=:node""", **ref(execution), output=packed(output))
        record(db, execution, "effect.committed", service=worker, attempt=token, metadata=output)
        return True
    if kind == "condition":
        evidence_context = {**execution["context"], **invoice_fields(db, actor, invoice)}
        branch, evidence = condition(config, evidence_context)
    elif kind == "wait_receipt":
        context = execution["context"]
        if not set(context["issue_codes"]) & RECEIPT_CODES:
            fail(409, "receipt_wait_not_applicable", "La conciliación no identificó una falta de recepción.")
        wait = {"state": "WAITING_FOR_EVENT", "seconds": config["seconds"], "subject": context["order_id"],
                "version": context["order_version"]}
    elif kind == "ai_investigate":
        branch, evidence, wait = investigate_with_ai(db, actor, invoice)
    elif kind == "delay":
        wait = {"state": "WAITING_FOR_TIMER", "seconds": config["seconds"]}
    elif kind == "review_invoice":
        context = execution["context"]
        if (invoice["status"] != "REVIEW_PENDING" or invoice["version"] != context.get("invoice_version")
                or str(invoice["current_run_id"]) != context.get("match_id")):
            fail(409, "review_not_ready", "La revisión requiere la conciliación vigente de esta ejecución.")
        if context.get("reconciliation") not in matching.APPROVABLE:
            fail(409, "review_not_ready", "La conciliación requiere resolver las discrepancias.")
        identifier = uuid4()
        run(db, """INSERT INTO automation_tasks(org_id,id,execution_id,node_id,state,priority,invoice_version,match_id,due_at)
           VALUES (:org,:task,:id,:node,'OPEN',:priority,:version,:match,clock_timestamp()+make_interval(secs => :seconds))""",
            **ref(execution), task=identifier, priority=config["priority"], version=invoice["version"],
            match=invoice["current_run_id"], seconds=config["seconds"])
        evidence = {"task_id": identifier, "match_id": invoice["current_run_id"]}
        wait = {"state": "WAITING_FOR_HUMAN", "seconds": config["seconds"]}
    elif kind in {"inspect_invoice", "summary"}:
        evidence = invoice_fields(db, actor, invoice)
    elif kind == "notification":
        evidence = {"notification": config["message"]}
    elif kind == "end":
        branch = None

    close_attempt(db, execution, token)
    if wait:
        step_state(db, execution, "WAITING", output=evidence)
        transition(db, execution, action="node.waiting", worker=worker, attempt=token, result=evidence, **wait)
    else:
        advance(db, execution, node, branch, worker=worker, attempt=token, result=evidence)
    return False


def investigate_with_ai(db, actor, invoice):
    try:
        context = invoke(db, actor, "get_reconciliation_result", Scope(resource_id=invoice["id"]))
    except HTTPException as exc:
        return "no", {"ai_state": GENERATION_BLOCKED, "evidence_state": exc.detail["code"]}, {}
    return "no", {"ai_state": GENERATION_BLOCKED, "evidence_state": context.state,
                  "match_id": context.facts.get("match_id")}, {}


def classify(exc):
    if isinstance(exc, HTTPException):
        return exc.detail["code"], False
    if isinstance(exc, DBAPIError):
        code = getattr(exc.orig, "sqlstate", None)
        if code in TRANSIENT_CODES or exc.connection_invalidated:
            return "database_transient", True
    return "step_error", False


def reject_attempt(db, ticket, worker, code, transient):
    execution = fenced(db, ticket)
    if not execution:
        return
    token = ticket[2]
    step = step_get(db, execution)
    close_attempt(db, execution, token, state="FAILED", error=code)
    if transient and step["attempts"] < MAX_ATTEMPTS:
        step_state(db, execution, "READY", output={"code": code})
        transition(db, execution, "RETRY_SCHEDULED", "attempt.retry_scheduled", worker=worker, attempt=token,
                   result={"code": code}, seconds=2 ** step["attempts"] + token.int % 3)
    else:
        incident(db, execution, worker, code, attempt=token)


def dispatch(db):
    event = one(db, """SELECT * FROM automation_outbox WHERE handled_at IS NULL AND available_at<=clock_timestamp()
                   ORDER BY available_at,id LIMIT 1 FOR UPDATE SKIP LOCKED""")
    if not event:
        return False
    applied = "DELIVERED"
    if event["kind"] == INVOICE_VALIDATED:
        try:
            with db.begin_nested():
                actor = active_actor(db, event["org_id"], event["actor_id"], event["correlation_id"], delegated=True)
                version = one(db, """SELECT workflow_id,revision FROM automation_versions
                   WHERE org_id=:org AND event_type=:kind AND state='PUBLISHED' AND published_at<=:when
                   ORDER BY published_at DESC LIMIT 1""", org=event["org_id"], kind=event["kind"],
                              when=event["occurred_at"])
                if version:
                    start(db, actor, version["workflow_id"], version["revision"], event["subject_id"], event=event)
        except HTTPException as exc:
            if exc.detail["code"] == "runtime_capacity":
                applied = None if event["attempts"] < 4 else "EXHAUSTED"
        except DBAPIError as exc:
            _, transient = classify(exc)
            applied = None if transient and event["attempts"] < 4 else "EXHAUSTED"
    run(db, """UPDATE automation_outbox SET attempts=attempts+1,disposition=:disposition,
       handled_at=CASE WHEN CAST(:disposition AS text) IS NOT NULL THEN clock_timestamp() ELSE NULL END,
       available_at=clock_timestamp()+make_interval(secs => :seconds) WHERE org_id=:org AND id=:id""",
        org=event["org_id"], id=event["id"], disposition=applied, seconds=2 ** (event["attempts"] + 1))
    return True


def cancel(db, actor, identifier):
    execution = execution_locked(db, actor.org_id, identifier)
    if actor.user_id != execution["initiator_id"]:
        actor.require("automation.manage")
    if execution["state"] == "CANCELLED":
        return
    if execution["state"] in TERMINAL:
        fail(409, "execution_terminal", "La ejecución ya finalizó.")
    close_open_task(db, execution, "CANCELLED")
    ai_store.cancel_workflow_run(db, actor.org_id, identifier, "workflow-cancel")
    if execution["lease_token"]:
        close_attempt(db, execution, execution["lease_token"], state="CANCELLED")
    step = step_get(db, execution)
    if step:
        step_state(db, execution, "CANCELLED", output=step["effect"] or step["output"])
    transition(db, execution, "CANCELLED", "execution.cancelled", actor=actor.user_id,
               result={"committed_effect_preserved": bool(step and step["effect"])})
