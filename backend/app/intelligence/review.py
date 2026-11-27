from copy import deepcopy
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from pydantic import ValidationError

from ..automation.access import active_actor
from ..enterprise.core import audit, checked_version, fail, one, rows, run
from ..payables import documents, invoices
from ..payables.models import InvoiceLineInput
from ..payables.parsers import HEADERS, LINE_FIELDS
from ..sourcing.common import packed, paged, public
from . import agents, knowledge, store


def current_document(db, actor, document_id, lock=False):
    actor.require("ap.read")
    document = documents.get_document(db, actor, document_id, lock=lock)
    extraction = documents.extraction(document_id, db, actor)
    last = one(db, """SELECT id,document_id,document_version,extraction_version,digest,state,overrides,reason,created_at
             FROM ai_document_reviews WHERE org_id=:org AND document_id=:id AND document_version=:version""",
               org=actor.org_id, id=document_id, version=document["version"])
    return document, extraction, last


def document_payload(extraction, corrections):
    result = deepcopy(extraction["result"]["payload"]) if extraction else {}
    for item in corrections:
        if item.field in HEADERS:
            result[item.field] = item.value
            continue
        path = item.field.split(".")
        lines = result.get("lines", [])
        if (len(path) != 3 or path[0] != "lines" or not path[1].isdigit()
                or int(path[1]) not in range(1, len(lines)+1) or path[2] not in LINE_FIELDS):
            fail(422, "correction_field_invalid", "La corrección debe identificar un campo admitido de la extracción.")
        lines[int(path[1])-1][path[2]] = item.value
    return result


def financial_validation(payload):
    if not payload.get("lines") or not payload.get("reported_total"):
        return {"state": "INSUFFICIENT"}
    try:
        entries = []
        for position, raw in enumerate(payload["lines"], 1):
            line = {**raw, "order_position": int(raw.get("order_position", position))}
            entries.append(invoices.line_amounts(InvoiceLineInput.model_validate(line)))
        expected = sum((line["total"] for line in entries), Decimal("0"))
        reported = Decimal(payload["reported_total"])
        if not reported.is_finite():
            return {"state": "INVALID"}
    except (ValidationError, InvalidOperation, ValueError, TypeError):
        return {"state": "INVALID"}
    return {"state": "MATCH" if expected == reported else "MISMATCH",
            "computed": format(expected, "f"), "reported": format(reported, "f")}


def workspace(db, actor, identifier):
    document, extraction, last = current_document(db, actor, identifier)
    from .contracts import DocumentCorrection
    corrections = [DocumentCorrection.model_validate(item) for item in last["overrides"]] if last else []
    return {"document": public(document), "extraction": extraction, "review": public(last),
            "financial": financial_validation(document_payload(extraction, corrections))}


def review_document(db, actor, identifier, data, key):
    actor.require("ap.write")
    document, extracted, previous = current_document(db, actor, identifier, lock=True)
    checked_version(document["version"], data.document_version)
    args = {**actor.bindings(), "doc": identifier, "doc_version": data.document_version, "key": store.hash_key(key)}
    corrections = [item.model_dump() for item in data.corrections]
    if previous:
        existing_key = one(db, "SELECT request_key FROM ai_document_reviews WHERE org_id=:org AND id=:id",
                           org=actor.org_id, id=previous["id"])
        if (existing_key["request_key"] == args["key"] and previous["state"] == data.state
                and previous["overrides"] == corrections and previous["reason"] == data.reason
                and previous["extraction_version"] == data.extraction_version):
            return public(previous)
        fail(409, "document_review_locked", "Esta versión ya tiene una revisión confirmada.")
    if not extracted or extracted["document_version"] != data.extraction_version:
        fail(409, "document_extraction_changed", "La extracción ya no coincide con la revisión.")
    if len({item.field for item in data.corrections}) != len(data.corrections):
        fail(422, "correction_field_duplicated", "Especificá un valor por campo.")
    payload = document_payload(extracted, data.corrections)
    financial = financial_validation(payload)
    if data.state == "CONFIRMED" and document["kind"] == "INVOICE" and financial["state"] != "MATCH":
        fail(409, "extraction_amounts_unverified", "Corregí los importes o devolvé la extracción a revisión.")
    identity = uuid4()
    run(db, """INSERT INTO ai_document_reviews(org_id,id,document_id,document_version,extraction_version,
         digest,actor_id,state,overrides,reason,request_key)
         VALUES(:org,:id,:doc,:doc_version,:extraction,:hash,:actor,:state,CAST(:values AS jsonb),:reason,:key)""",
        **args, id=identity, extraction=data.extraction_version, hash=document["sha256"], state=data.state,
        values=packed(corrections), reason=data.reason)
    audit(db, actor, "ai.document.review", "ap_document", identifier, new=data.state,
          metadata={"review_id": identity, "version": data.document_version, "amount_validation": financial["state"]})
    return workspace(db, actor, identifier)["review"]


def proposals(db, actor, limit, offset):
    actor.require("ai.review")
    result = rows(db, f"""SELECT {store.PROPOSAL_FIELDS} FROM ai_proposals WHERE org_id=:org
                    ORDER BY expires_at DESC,id DESC LIMIT :limit OFFSET :offset""",
                  org=actor.org_id, limit=limit+1, offset=offset)
    return paged(result, limit, offset)


def decide(db, actor, identifier, data, key):
    actor = active_actor(db, actor.org_id, actor.user_id, actor.correlation)
    actor.require("ai.review")
    actor.require("ap.decide")
    args = {**actor.bindings(), "id": identifier, "key": store.hash_key(key)}
    ref = one(db, "SELECT run_id FROM ai_proposals WHERE org_id=:org AND id=:id", **args)
    if not ref:
        fail(404, "proposal_not_found", "No se encontró la propuesta.")
    entry = store.get_run(db, actor, ref["run_id"], lock=True)
    current = one(db, """SELECT *,clock_timestamp()<expires_at AS timely FROM ai_proposals
                      WHERE org_id=:org AND id=:id FOR UPDATE""", **args)
    if current["requester"] == actor.user_id:
        fail(403, "separation_of_duties", "Otra persona autorizada debe revisar el resultado.")
    if current["request_key"] == args["key"] and current["reviewer"] == actor.user_id:
        if current["state"] != data.state or current["version"] != data.version+1 or current["reason"] != data.reason:
            fail(409, "idempotency_conflict", "La clave corresponde a otra decisión.")
        return one(db, f"SELECT {store.PROPOSAL_FIELDS} FROM ai_proposals WHERE org_id=:org AND id=:id", **args)
    checked_version(current["version"], data.version)
    if not current["timely"] or current["state"] != "OPEN":
        fail(409, "proposal_inactive", "La propuesta ya fue resuelta o expiró.")
    invoice, _ = invoices.locked_invoice(db, actor, current["resource_id"])
    _, context = agents.load_context(db, actor, entry)
    if invoice["version"] != current["resource_version"] or knowledge.digest(context.facts) != current["digest"]:
        fail(409, "proposal_evidence_stale", "El expediente cambió. Volvé a preparar una propuesta.")
    run(db, """UPDATE ai_proposals SET state=:state,version=version+1,reviewer=:actor,reason=:reason,
               request_key=:key,decided_at=clock_timestamp() WHERE org_id=:org AND id=:id""",
        **args, state=data.state, reason=data.reason)
    run(db, """UPDATE ai_runs SET state='COMPLETED' WHERE org_id=:org AND id=:id""",
        org=actor.org_id, id=entry["id"])
    store.event(db, actor.org_id, entry["id"], "proposal.reviewed", actor=actor.user_id,
                detail={"state": data.state, "proposal": identifier})
    audit(db, actor, "ai.proposal.review", "ai_proposal", identifier, "OPEN", data.state,
          metadata={"run": entry["id"], "resource_version": current["resource_version"], "digest": current["digest"]})
    return one(db, f"SELECT {store.PROPOSAL_FIELDS} FROM ai_proposals WHERE org_id=:org AND id=:id", **args)
