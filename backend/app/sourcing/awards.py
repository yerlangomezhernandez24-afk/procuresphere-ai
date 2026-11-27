from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter
from pydantic import Field

from ..enterprise.auth import DB, APIModel, Principal
from ..enterprise.contracts import Reason, Version
from ..enterprise.core import audit, checked_version, fail, one, rows, run
from .common import (
    Command,
    Key,
    Mutation,
    Record,
    different,
    idem_args,
    money,
    packed,
    public,
    replay,
    require_state,
    save_result,
)
from .rfqs import find_rfq
from .suppliers import eligible_supplier
from .views import ComparisonView

router = APIRouter(prefix="/rfqs", tags=["evaluation and awards"])


class Quality(APIModel):
    quote_id: UUID
    score: int = Field(ge=0, le=100)
    evidence: Reason


class Evaluation(APIModel):
    quality: list[Quality] = Field(default_factory=list, max_length=25)


class Proposal(Evaluation):
    version: Version
    quote_id: UUID
    justification: Reason


def comparison(db: DB, rfq, data: Evaluation) -> dict:
    require_state(rfq["state"], {"CLOSED", "EVALUATING", "AWARDED"})
    choices = rows(db, """
        SELECT q.id,q.supplier_id,q.revision,q.state,q.currency,q.total,q.lead_days,q.valid_until,q.terms,
          q.comments,q.lines,s.trade_name AS supplier,s.state AS supplier_state
        FROM quote_revisions q JOIN suppliers s ON q.org_id=s.org_id AND q.supplier_id=s.id
        WHERE q.org_id=:org AND q.rfq_id=:id AND q.state IN ('SUBMITTED','SELECTED','NOT_SELECTED')
        ORDER BY q.id
    """, org=rfq["org_id"], id=rfq["id"])
    manual = {entry.quote_id: entry for entry in data.quality}
    if len(manual) != len(data.quality) or manual.keys() - {choice["id"] for choice in choices}:
        fail(422, "invalid_manual_scores", "Indicá un valor único para cada oferta evaluada.")
    weights = rfq["weights"]
    date = datetime.now(UTC).date()
    eligible = []
    for quote in choices:
        exclusions = []
        if quote["supplier_state"] != "ACTIVE":
            exclusions.append("supplier_not_eligible")
        if quote["valid_until"] < date:
            exclusions.append("quotation_expired")
        if quote["currency"] != rfq["currency"] or quote["total"] <= 0 or quote["lead_days"] <= 0:
            exclusions.append("incompatible_quotation")
        if weights["quality"] and quote["id"] not in manual:
            exclusions.append("manual_score_missing")
        quote["exclusions"] = exclusions
        if not exclusions:
            eligible.append(quote)
    min_total = min((q["total"] for q in eligible), default=Decimal(1))
    min_days = min((q["lead_days"] for q in eligible), default=1)
    for quote in choices:
        quality = manual.get(quote["id"])
        quote["components"] = []
        quote["score"] = None
        if quote["exclusions"]:
            continue
        values = {
            "price": (quote["total"], min_total / quote["total"] * 100, "Total calculado de la revisión"),
            "delivery": (quote["lead_days"], Decimal(min_days)/quote["lead_days"]*100, "Días declarados"),
            "quality": (quality.score if quality else None, Decimal(quality.score if quality else 0),
                        quality.evidence if quality else "Criterio sin peso"),
        }
        total = Decimal(0)
        for criterion, (value, normalized, evidence) in values.items():
            score = money(normalized * weights[criterion] / 100)
            total += score
            quote["components"].append({"criterion": criterion, "value": value, "normalized": money(normalized),
                                        "weight": weights[criterion], "contribution": score, "evidence": evidence})
        quote["score"] = total
    choices.sort(key=lambda q: (q["score"] is None, -(q["score"] or 0), q["total"], q["lead_days"], q["id"]))
    return {"method": "relative-min-v1", "publication_version": rfq["publication_version"],
            "currency": rfq["currency"], "weights": weights, "offers": choices}


@router.post("/{rfq_id}/comparison", response_model=ComparisonView)
def compare(rfq_id: UUID, data: Evaluation, db: DB, actor: Principal) -> Record:
    actor.require("procurement.read")
    item = find_rfq(db, actor.org_id, rfq_id)
    if item["state"] == "AWARDED":
        record = one(db, "SELECT evaluation FROM sourcing_awards WHERE org_id=:org AND rfq_id=:id AND state='CONFIRMED'",
                     org=actor.org_id, id=rfq_id)
        if record:
            return record["evaluation"]
    return public(comparison(db, item, data))


@router.post("/{rfq_id}/awards", status_code=201)
def propose(rfq_id: UUID, data: Proposal, db: DB, actor: Principal, idempotency_key: Key) -> Mutation:
    actor.require("sourcing.write")
    item = find_rfq(db, actor.org_id, rfq_id, lock=True)
    args = idem_args(actor, "award.propose", rfq_id, idempotency_key, data)
    if cached := replay(db, args):
        return cached
    if one(db, """
        SELECT id FROM sourcing_awards WHERE org_id=:org AND rfq_id=:id AND state IN ('PROPOSED','CONFIRMED')
    """, org=actor.org_id, id=rfq_id):
        fail(409, "duplicate_award", "La RFQ ya tiene una propuesta o adjudicación vigente.")
    checked_version(item["version"], data.version)
    require_state(item["state"], {"EVALUATING"})
    evaluation = comparison(db, item, data)
    quote = next((entry for entry in evaluation["offers"] if entry["id"] == data.quote_id), None)
    if quote is None:
        fail(404, "quotation_not_found", "La revisión no es una oferta presentada para esta RFQ.")
    eligible_supplier(db, actor.org_id, quote["supplier_id"])
    if quote["exclusions"]:
        fail(409, quote["exclusions"][0], "La oferta elegida no es elegible.")
    id = uuid4()
    run(db, """
        INSERT INTO sourcing_awards(org_id,id,rfq_id,supplier_id,quote_id,proposed_by,justification,evaluation)
        VALUES (:org,:id,:rfq,:supplier,:quote,:actor,:why,CAST(:evaluation AS jsonb))
    """, **actor.bindings(), id=id, rfq=rfq_id, supplier=quote["supplier_id"], quote=quote["id"],
        why=data.justification, evaluation=packed(evaluation))
    revision = run(db, """
        UPDATE rfqs SET version=version+1,updated_at=now() WHERE org_id=:org AND id=:id RETURNING version
    """, org=actor.org_id, id=rfq_id).scalar_one()
    audit(db, actor, "award.proposed", "award", id, new="PROPOSED",
          metadata={"rfq_id": rfq_id, "quote_id": quote["id"], "reason": data.justification})
    return save_result(db, args, Mutation(id=id, state="PROPOSED", version=revision))


@router.post("/{rfq_id}/awards/{award_id}/{action}")
def decide(rfq_id: UUID, award_id: UUID, action: Literal["confirm", "reject"], data: Command,
           db: DB, actor: Principal, idempotency_key: Key) -> Mutation:
    actor.require("award.review")
    item = find_rfq(db, actor.org_id, rfq_id, lock=True)
    award = one(db, """
        SELECT a.*,q.valid_until,q.state AS quote_state FROM sourcing_awards a
        JOIN quote_revisions q ON q.org_id=a.org_id AND q.id=a.quote_id
        WHERE a.org_id=:org AND a.rfq_id=:rfq AND a.id=:id
    """, org=actor.org_id, rfq=rfq_id, id=award_id)
    if award is None:
        fail(404, "award_not_found", "No se encontró la propuesta.")
    different(award["proposed_by"], actor.user_id, "La propuesta requiere una decisión de otra identidad.")
    args = idem_args(actor, "award." + action, award_id, idempotency_key, data)
    if cached := replay(db, args):
        return cached
    if award["state"] != "PROPOSED":
        fail(409, "duplicate_award", "Ya se decidió esta propuesta.")
    checked_version(item["version"], data.version)
    if action == "confirm":
        eligible_supplier(db, actor.org_id, award["supplier_id"])
        if award["valid_until"] < datetime.now(UTC).date():
            fail(409, "quotation_expired", "La revisión elegida venció.")
        require_state(award["quote_state"], {"SUBMITTED"})
        run(db, """
            UPDATE quote_revisions SET state=CASE WHEN id=:quote THEN 'SELECTED' ELSE 'NOT_SELECTED' END,
              version=version+1
            WHERE org_id=:org AND rfq_id=:rfq AND state='SUBMITTED'
        """, org=actor.org_id, rfq=rfq_id, quote=award["quote_id"])
    elif not data.reason:
        fail(422, "reason_required", "Registrá el motivo del rechazo.")
    state = "CONFIRMED" if action == "confirm" else "REJECTED"
    run(db, """
        UPDATE sourcing_awards SET state=:state,confirmed_by=:actor,confirmed_at=clock_timestamp()
        WHERE org_id=:org AND id=:id
    """, **actor.bindings(), id=award_id, state=state)
    revision = run(db, """
        UPDATE rfqs SET state=:state,version=version+1,updated_at=now()
        WHERE org_id=:org AND id=:id RETURNING version
    """, org=actor.org_id, id=rfq_id, state="AWARDED" if action == "confirm" else "EVALUATING").scalar_one()
    audit(db, actor, "award." + action, "award", award_id, "PROPOSED", state,
          metadata={"rfq_id": rfq_id, "quote_id": award["quote_id"], "reason": data.reason})
    return save_result(db, args, Mutation(id=award_id, state=state, version=revision))
