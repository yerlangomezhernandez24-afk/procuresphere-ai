from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response

from ..automation.access import active_actor
from ..enterprise.auth import DB, Principal, SessionToken
from ..enterprise.budgets import Limit, Offset
from ..enterprise.core import rows
from ..sourcing.common import Key, paged
from . import agents, capabilities, knowledge, mcp_server, review, store, tools
from .contracts import (
    AgentView,
    Capability,
    Citation,
    DocumentDecision,
    DocumentReview,
    Empty,
    EvaluationView,
    GrantInput,
    GrantView,
    ModelBenchmark,
    Page,
    Policy,
    PolicyInput,
    Proposal,
    Retrieval,
    ReviewDecision,
    RunDetail,
    RunInput,
    RunState,
    RuntimeHealth,
    RunView,
    ToolView,
)

router = APIRouter(prefix="/ai", tags=["Inteligencia local"])
Search = Annotated[str, Query(min_length=1, max_length=600)]


@router.get("/agents")
def catalog(db: DB, actor: Principal) -> list[AgentView]:
    return agents.catalog(db, actor)


@router.get("/capabilities")
def registry(db: DB, actor: Principal) -> list[Capability]:
    return capabilities.registry(db, actor)


@router.get("/benchmark")
def local_benchmark(actor: Principal) -> ModelBenchmark:
    return capabilities.benchmark(actor)


@router.get("/tools")
def catalog_tools(actor: Principal) -> list[ToolView]:
    return tools.catalog(actor)


@router.get("/runtime")
def status(request: Request, db: DB, actor: Principal) -> RuntimeHealth:
    actor.require("ai.use")
    return store.health(db, request.app.state.ai_enabled, actor.org_id)


@router.get("/runs")
def runs(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0,
         state: RunState | None = None) -> Page[RunView]:
    return store.list_runs(db, actor, limit, offset, state)


@router.post("/runs", status_code=202)
def create(data: RunInput, db: DB, actor: Principal, idempotency_key: Key) -> RunDetail:
    actor = active_actor(db, actor.org_id, actor.user_id, actor.correlation)
    identifier = store.enqueue(db, actor, data, key=idempotency_key)
    return store.run_detail(db, actor, identifier)


@router.get("/runs/{identifier}")
def detail(identifier: UUID, db: DB, actor: Principal) -> RunDetail:
    return store.run_detail(db, actor, identifier)


@router.post("/runs/{identifier}/cancel")
def cancel(identifier: UUID, _data: Empty, db: DB, actor: Principal) -> RunDetail:
    store.cancel(db, actor, identifier)
    return store.run_detail(db, actor, identifier)


@router.get("/knowledge")
def policies(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0) -> Page[Policy]:
    return knowledge.list_policies(db, actor, limit, offset)


@router.post("/knowledge", status_code=201)
def add_policy(data: PolicyInput, db: DB, actor: Principal) -> Policy:
    actor = active_actor(db, actor.org_id, actor.user_id, actor.correlation)
    return knowledge.publish(db, actor, data)


@router.get("/knowledge/search")
def search(q: Search, db: DB, actor: Principal) -> Retrieval:
    return knowledge.search(db, actor, q)


@router.get("/knowledge/passages/{identifier}")
def passage(identifier: UUID, db: DB, actor: Principal) -> Citation:
    return knowledge.can_display(db, actor, identifier)


@router.get("/knowledge/{identifier}/{revision}")
def policy(identifier: UUID, revision: int, db: DB, actor: Principal) -> Policy:
    return knowledge.policy_view(db, actor, identifier, revision)


@router.get("/documents/{identifier}")
def document(identifier: UUID, db: DB, actor: Principal) -> dict:
    return review.workspace(db, actor, identifier)


@router.post("/documents/{identifier}/review")
def review_extraction(identifier: UUID, data: DocumentDecision, db: DB, actor: Principal,
                      idempotency_key: Key) -> DocumentReview:
    actor = active_actor(db, actor.org_id, actor.user_id, actor.correlation)
    return review.review_document(db, actor, identifier, data, idempotency_key)


@router.get("/proposals")
def proposal_list(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0) -> Page[Proposal]:
    return review.proposals(db, actor, limit, offset)


@router.post("/proposals/{identifier}/decision")
def proposal_decision(identifier: UUID, data: ReviewDecision, db: DB, actor: Principal,
                      idempotency_key: Key) -> Proposal:
    return review.decide(db, actor, identifier, data, idempotency_key)


@router.get("/evaluations")
def evaluations(db: DB, actor: Principal, limit: Limit = 40, offset: Offset = 0) -> Page[EvaluationView]:
    actor.require("ai.use")
    values = rows(db, """SELECT id,model,model_digest,agent,dataset_hash,verdict,metrics,created_at
                     FROM ai_evaluations WHERE org_id=:org ORDER BY created_at DESC,id DESC LIMIT :lim OFFSET :off""",
                  org=actor.org_id, lim=limit+1, off=offset)
    return paged(values, limit, offset)


@router.post("/mcp/grants", status_code=201)
def create_grant(data: GrantInput, db: DB, actor: Principal, token: SessionToken) -> GrantView:
    return mcp_server.grant(db, actor, token, data)


@router.post("/mcp/grants/{identifier}/revoke", status_code=204)
def revoke_grant(identifier: UUID, _data: Empty, db: DB, actor: Principal):
    mcp_server.revoke(db, actor, identifier)
    return Response(status_code=204)
