from threading import Event, Thread
from time import monotonic

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from . import agents, store
from .capabilities import EVIDENCE_READY, GENERATION_BLOCKED, isolated_proposal_fixture
from .model import DIGEST, ModelFailure, Ollama


def work_once(service, identity, adapter=None, *, after_inference=None, before_commit=None, after_commit=None):
    if adapter is not None and not isolated_proposal_fixture(service):
        raise ValueError("El adaptador de ensayo requiere una base sintética aislada.")
    with service.engine.connect() as connection:
        if not connection.execute(text("SELECT pg_try_advisory_lock(202611250503)")).scalar_one():
            return False
        try:
            return execute_claim(service, identity, adapter, after_inference, before_commit, after_commit)
        finally:
            if not connection.invalidated:
                connection.execute(text("SELECT pg_advisory_unlock(202611250503)"))


def execute_claim(service, identity, adapter, after_inference, before_commit, after_commit):
    with service.sessions.begin() as db:
        entry = store.claim(db, identity)
    if not entry:
        return False
    output, inference, context, error = None, None, None, None
    state = "FAILED"
    model_detail = {}
    try:
        with service.sessions.begin() as db:
            actor = store.check_actor(db, entry)
            tool, context = agents.load_context(db, actor, entry)
            evaluation = (agents.evaluate_status(db, actor.org_id, entry["agent"], DIGEST, tool=tool)
                          if adapter is not None else GENERATION_BLOCKED)
            store.event(db, actor.org_id, entry["id"], "evidence.retrieved", service=identity,
                        detail={"tool": tool, "transport": "registry", "references": len(context.evidence)})
        if adapter is None:
            output = agents.operational_result(entry, tool, context)
        else:
            output, inference = agents.selection(entry, context, adapter, evaluation)
        if output.outcome in {"SUPPORTED", EVIDENCE_READY}:
            state = "WAITING_REVIEW" if (inference is not None and entry["agent"] == "reconciliation") else "COMPLETED"
        else:
            state = "ABSTAINED"
    except ModelFailure as failure:
        error = failure.code
        state = "TIMED_OUT" if error == "MODEL_TIMEOUT" else "FAILED"
        inference = failure.inference
        model_detail = {"violation": failure.violation, "calls": failure.calls, "elapsed_ms": failure.elapsed_ms}
        if context:
            output = agents.baseline(context, outcome=error, evaluation=evaluation, origin="GENERATION_REJECTED")
    except HTTPException as failure:
        error = failure.detail["code"]
    if after_inference:
        after_inference()
    with service.sessions.begin() as db:
        if not store.lease_current(db, entry):
            return True
        if output:
            try:
                actor = store.check_actor(db, entry)
                tool, existing = agents.load_context(db, actor, entry)
                if (output.origin == "GENERATION_VALIDATED" and
                        agents.evaluate_status(db, actor.org_id, entry["agent"], DIGEST, tool=tool) != agents.APPROVED):
                    current_gate = GENERATION_BLOCKED
                    state, error = "ABSTAINED", "MODEL_EVALUATION_CHANGED"
                    output = agents.baseline(existing, outcome=error, evaluation=current_gate)
                if existing != context:
                    state, error, output = "ABSTAINED", "EVIDENCE_CHANGED", None
            except HTTPException as failure:
                state, error, output = "FAILED", failure.detail["code"], None
        store.finish(db, entry, identity, state, error=error, output=output, inference=inference, model_detail=model_detail)
        if before_commit:
            before_commit(entry)
    if after_commit:
        after_commit(entry)
    return True


class Runner:
    def __init__(self, service, identity, enabled):
        self.service, self.identity = service, identity + "-ai"
        self.stop_signal = Event()
        self.thread = Thread(target=self.poll, name="procuresphere-evidence", daemon=True)
        self.probe_thread = Thread(target=self.observe_model, name="procuresphere-probe", daemon=True) if enabled else None

    def start(self):
        self.thread.start()
        if self.probe_thread:
            self.probe_thread.start()
        return self

    def stop(self):
        self.stop_signal.set()
        self.thread.join(timeout=1)

    def observe_model(self):
        adapter = Ollama(True)
        while not self.stop_signal.is_set():
            status = adapter.probe()
            if self.stop_signal.is_set():
                return
            try:
                with self.service.sessions.begin() as db:
                    store.record_probe(db, status)
            except DBAPIError:
                pass
            self.stop_signal.wait(30)

    def poll(self):
        cleanup = 0.0
        while not self.stop_signal.is_set():
            try:
                if monotonic() >= cleanup:
                    with self.service.sessions.begin() as db:
                        store.prune(db, self.identity)
                    cleanup = monotonic() + 60
                if not work_once(self.service, self.identity):
                    self.stop_signal.wait(0.35)
            except DBAPIError:
                self.stop_signal.wait(2)
            except Exception:
                # Persistent leases bound retries and expose exhaustion without logging input or raw model output.
                self.stop_signal.wait(2)
