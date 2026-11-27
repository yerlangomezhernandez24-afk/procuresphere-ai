from ..enterprise.core import checked_version, fail, one, run
from ..payables.models import DecisionInput as FinancialDecision
from ..payables.review import decide as decide_financial
from .access import active_actor
from .runtime import advance, current_invoice
from .store import execution_locked, record, ref, task_get, version_for_execution

DECISIONS = {
    "approve": ("APPROVED", "APPROVED_FOR_SIMULATION", "yes"),
    "reject": ("REJECTED", "REJECTED", "no"),
    "request_information": ("INFORMATION_REQUESTED", "RETURNED_FOR_CORRECTION", "information"),
}


def authorize_task(db, actor, task_id):
    actor.require("automation.tasks")
    task = task_get(db, actor, task_id)
    execution = execution_locked(db, actor.org_id, task["execution_id"])
    current = one(db, """SELECT *,due_at>clock_timestamp() AS timely FROM automation_tasks
                      WHERE org_id=:org AND id=:task FOR UPDATE""", **ref(execution), task=task_id)
    active_actor(db, actor.org_id, execution["initiator_id"], execution["correlation_id"], delegated=True)
    actor = active_actor(db, actor.org_id, actor.user_id, execution["correlation_id"])
    actor.require("ap.decide")
    if actor.user_id == execution["initiator_id"]:
        fail(403, "separation_of_duties", "La persona que inició la ejecución no puede decidir su propia tarea.")
    return actor, execution, current


def obsolete_task(task, execution, version):
    checked_version(task["version"], version)
    if (task["state"] != "OPEN" or not task["timely"] or execution["state"] != "WAITING_FOR_HUMAN"
            or execution["node_id"] != task["node_id"]):
        fail(409, "task_not_open", "La tarea ya se resolvió, venció o se canceló.")


def take(db, actor, task_id, data):
    actor, execution, task = authorize_task(db, actor, task_id)
    if task["state"] == "OPEN" and task["timely"] and task["claimed_by"] == actor.user_id:
        return task_get(db, actor, task_id)
    obsolete_task(task, execution, data.revision)
    if task["claimed_by"] is not None:
        fail(409, "task_already_claimed", "Otra persona ya aceptó esta tarea.")
    run(db, """UPDATE automation_tasks SET claimed_by=:actor,version=version+1
            WHERE org_id=:org AND id=:task""", org=actor.org_id, actor=actor.user_id, task=task_id)
    record(db, execution, "task.claimed", actor=actor.user_id, metadata={"task_id": task_id})
    return task_get(db, actor, task_id)


def resolve(db, actor, task_id, data, key):
    actor, execution, task = authorize_task(db, actor, task_id)
    task_state, financial_state, branch = DECISIONS[data.decision]
    if task["request_key"] == key and task["decided_by"] == actor.user_id:
        if task["state"] != task_state or data.reason != task["reason"] or data.revision != task["version"] - 1:
            fail(409, "idempotency_conflict", "La clave corresponde a una decisión diferente.")
        return task_get(db, actor, task_id)
    obsolete_task(task, execution, data.revision)
    if task["claimed_by"] not in {None, actor.user_id}:
        fail(409, "task_already_claimed", "La tarea fue asignada a otra persona.")
    invoice = current_invoice(db, actor, execution, lock=True)
    if invoice["version"] != task["invoice_version"] or invoice["current_run_id"] != task["match_id"]:
        fail(409, "stale_task_evidence", "La evidencia financiera cambió. Repetí la conciliación.")
    result = decide_financial(invoice["id"], FinancialDecision(version=invoice["version"], decision=financial_state,
                              reason=data.reason), db, actor, f"workflow-task:{task_id}")
    run(db, """UPDATE automation_tasks SET state=:state,version=version+1,decided_by=:actor,request_key=:key,
        reason=:reason,resolved_at=clock_timestamp() WHERE org_id=:org AND id=:task""",
        **actor.bindings(), task=task_id, state=task_state, reason=data.reason, key=key)
    artifact = version_for_execution(db, execution)["artifact"]
    advance(db, execution, artifact["nodes"][execution["node_id"]], branch, actor=actor.user_id,
            result={"task_id": task_id, "review_state": task_state, "invoice_state": result.state,
                    "payment_executed": False})
    return task_get(db, actor, task_id)
