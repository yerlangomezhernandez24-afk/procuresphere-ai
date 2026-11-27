"""Independent review of corrections for deliveries proven not to have taken effect."""
import json
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter
from pydantic import Field

from ..automation.access import active_actor
from ..enterprise.auth import DB, APIModel, Principal
from ..enterprise.core import audit, fail, one, rows, run
from ..sourcing.common import public
from .contracts import Reason
from .security import checksum
from .worker import message

router = APIRouter(prefix="/integration", tags=["Integration corrections"])
KNOWN_SAFE = {"MAPPING_INVALID", "REMOTE_CONTRACT"}


class Proposal(APIModel):
    mapping_version: int = Field(ge=1, strict=True)
    reason: Reason


class Decision(APIModel):
    action: Literal["approve", "reject"]
    reason: Reason


def original(db, org, identifier, *, lock=False):
    value = one(db, """
        SELECT o.*,e.event_type,e.contract_version,e.resource_id,e.resource_type,e.occurred_at,e.correlation_id,
          e.causation_id,e.source,e.source_id,e.payload,c.state AS connector_state,c.revoked
        FROM integration_outbox o JOIN integration_events e ON e.org_id=o.org_id AND e.id=o.event_id
        JOIN integration_connectors c ON c.org_id=o.org_id AND c.id=o.connector_id
        WHERE o.org_id=:org AND o.id=:id
    """ + (" FOR UPDATE OF o" if lock else ""), org=org, id=identifier)
    if not value:
        fail(404, "delivery_not_found", "La entrega no está disponible.")
    return value


def assessment(db, value):
    history = rows(db, """SELECT outcome FROM integration_attempts
        WHERE org_id=:org AND outbox_id=:id ORDER BY number""", org=value["org_id"], id=value["id"])
    observed = {row["outcome"] for row in history}
    if value["state"] != "DEAD" or not observed or observed - KNOWN_SAFE:
        return "EFFECT_UNKNOWN_OR_FINAL"
    if "REMOTE_CONTRACT" in observed:
        result = value["result"] or {}
        proof = result.get("pre_effect_rejection")
        raw = value["prepared"]
        if not raw or not proof or proof != {
            "id": str(value["id"]), "organization": str(value["org_id"]),
            "content_sha256": checksum(raw), "status": "REJECTED_BEFORE_EFFECT",
        }:
            return "EFFECT_UNKNOWN_OR_FINAL"
    return "REJECTED_BEFORE_EFFECT"


def view(row):
    data = dict(row)
    body = data.pop("payload")
    data["corrected_payload"] = json.loads(bytes(body)) if checksum(body) == data["content_sha256"] else None
    return public(data)


@router.get("/outbox/{identifier}/corrections")
def correction_history(identifier: UUID, db: DB, actor: Principal):
    actor.require("integration.read")
    old = original(db, actor.org_id, identifier)
    args = {"org": actor.org_id, "id": identifier}
    found = rows(db, """SELECT * FROM integration_corrections WHERE org_id=:org AND original_id=:id
                       ORDER BY submitted_at DESC,id LIMIT 25""", **args)
    maps = rows(db, """SELECT version FROM integration_mappings WHERE org_id=:org AND connector_id=:connector
                     AND version>:previous ORDER BY version DESC LIMIT 25""", org=actor.org_id,
                connector=old["connector_id"], previous=old["mapping_version"])
    return {"eligibility": assessment(db, old), "mapping_versions": [row["version"] for row in maps],
            "items": [view(row) for row in found]}


@router.post("/outbox/{identifier}/corrections", status_code=201)
def propose(identifier: UUID, data: Proposal, db: DB, actor: Principal):
    actor.require("integration.manage")
    old = original(db, actor.org_id, identifier, lock=True)
    args = {**actor.bindings(), "original": identifier, "connector": old["connector_id"], "version": data.mapping_version}
    previous = one(db, """SELECT * FROM integration_corrections WHERE org_id=:org AND original_id=:original
                          AND state IN ('PROPOSED','APPROVED')""", **args)
    if previous:
        if (previous["mapping_version"], previous["justification"], previous["submitted_by"]) == (
            data.mapping_version, data.reason, actor.user_id
        ):
            return view(previous)
        fail(409, "correction_exists", "Ya existe una corrección pendiente o aprobada.")
    if assessment(db, old) != "REJECTED_BEFORE_EFFECT":
        fail(409, "correction_unsafe", "El efecto externo requiere verificación o un contrato de rectificación.")
    if data.mapping_version <= old["mapping_version"]:
        fail(422, "correction_mapping", "Seleccioná una versión de mapa posterior a la original.")
    mapping = one(db, """SELECT fields FROM integration_mappings WHERE org_id=:org AND
                       connector_id=:connector AND version=:version""", **args)
    if not mapping:
        fail(404, "correction_mapping", "El mapa no pertenece al conector.")
    new_id = uuid4()
    try:
        raw = message({**old, "id": new_id, "fields": mapping["fields"], "mapping_version": data.mapping_version})
    except (ValueError, KeyError):
        fail(422, "correction_payload", "El mapa no produce un mensaje compatible para este evento.")
    item = one(db, """INSERT INTO integration_corrections(org_id,id,original_id,connector_id,mapping_version,payload,
                       content_sha256,justification,submitted_by)
                     VALUES(:org,:id,:original,:connector,:version,:raw,:hash,:reason,:actor) RETURNING *""",
               **args, id=new_id, raw=raw, hash=checksum(raw), reason=data.reason)
    audit(db, actor, "integration.correction.propose", "integration_correction", new_id, new="PROPOSED",
          metadata={"original_id": identifier, "mapping_version": data.mapping_version, "sha256": item["content_sha256"]})
    return view(item)


@router.post("/corrections/{identifier}/review")
def review(identifier: UUID, data: Decision, db: DB, actor: Principal):
    actor.require("integration.correction.review")
    args = {**actor.bindings(), "id": identifier}
    current = one(db, "SELECT original_id FROM integration_corrections WHERE org_id=:org AND id=:id", **args)
    if not current:
        fail(404, "correction_not_found", "La corrección no está disponible.")
    old = original(db, actor.org_id, current["original_id"], lock=True)
    item = one(db, "SELECT * FROM integration_corrections WHERE org_id=:org AND id=:id FOR UPDATE", **args)
    if item["submitted_by"] == actor.user_id:
        fail(403, "correction_separation", "La corrección requiere una identidad revisora distinta.")
    target = "APPROVED" if data.action == "approve" else "REJECTED"
    if item["state"] != "PROPOSED":
        if (item["state"], item["review_reason"], item["reviewed_by"]) == (target, data.reason, actor.user_id):
            return view(item)
        fail(409, "correction_reviewed", "Esta propuesta ya fue revisada.")
    if target == "APPROVED":
        proposer = active_actor(db, actor.org_id, item["submitted_by"], actor.correlation)
        proposer.require("integration.manage")
        if assessment(db, old) != "REJECTED_BEFORE_EFFECT" or old["connector_state"] != "ACTIVE" or old["revoked"]:
            fail(409, "correction_unsafe", "La entrega o el conector cambiaron durante la revisión.")
        if checksum(item["payload"]) != item["content_sha256"]:
            fail(409, "correction_integrity", "El contenido preparado no coincide con su huella.")
        run(db, """INSERT INTO integration_outbox(org_id,id,original_id,connector_id,event_id,mapping_version,max_attempts,prepared)
                   VALUES(:org,:id,:original,:connector,:event,:version,:attempts,:prepared)""", **args,
            original=item["original_id"], connector=item["connector_id"], event=old["event_id"],
            version=item["mapping_version"], attempts=old["max_attempts"], prepared=bytes(item["payload"]))
    updated = one(db, """UPDATE integration_corrections SET state=:state,reviewed_at=clock_timestamp(),
                          reviewed_by=:actor,review_reason=:reason WHERE org_id=:org AND id=:id RETURNING *""",
                  **args, state=target, reason=data.reason)
    audit(db, actor, "integration.correction." + data.action, "integration_correction", identifier, "PROPOSED", target,
          metadata={"original_id": item["original_id"], "sha256": item["content_sha256"]})
    return view(updated)
