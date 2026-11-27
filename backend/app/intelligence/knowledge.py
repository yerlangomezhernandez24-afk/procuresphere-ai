import hashlib
from uuid import uuid4

from ..enterprise.core import audit, checked_version, fail, one, rows, run
from ..payables.documents import get_document
from ..sourcing.common import packed, paged
from .contracts import Citation, Retrieval

FIELDS = """id,revision,code,title,scope,valid_from,valid_until,withdrawn,digest,rule_key,rule_value,
            original_document_id,created_at"""
VISIBLE = """(k.scope='INTERNAL' OR :restricted)"""
CURRENT = """NOT EXISTS(SELECT 1 FROM ai_knowledge newer WHERE newer.org_id=k.org_id AND newer.id=k.id
                        AND newer.revision>k.revision AND newer.valid_from<=current_date)"""
LIVE = """k.valid_from<=current_date AND NOT k.withdrawn AND (k.valid_until IS NULL OR k.valid_until>=current_date)"""


def digest(data):
    return hashlib.sha256(packed(data).encode("utf-8")).hexdigest()


def source_access(actor):
    actor.require("ai.use")
    return {"org": actor.org_id, "restricted": actor.has("ai.knowledge.manage")}


def policy_view(db, actor, identifier, revision):
    args = {**source_access(actor), "id": identifier, "revision": revision}
    result = one(db, f"""SELECT {FIELDS} FROM ai_knowledge k
        WHERE k.org_id=:org AND k.id=:id AND k.revision=:revision AND {VISIBLE}""", **args)
    if not result:
        fail(404, "policy_not_found", "La política no está disponible.")
    return result


def publish(db, actor, data):
    actor.require("ai.knowledge.manage")
    args = {**actor.bindings(), "code": data.code}
    run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:lock,0))", lock=f"ai-policy:{actor.org_id}:{data.code}")
    head = one(db, """SELECT id,revision,valid_from FROM ai_knowledge
                WHERE org_id=:org AND code=:code ORDER BY revision DESC LIMIT 1""", **args)
    checked_version(head["revision"] if head else 0, data.revision)
    if head and data.valid_from < head["valid_from"]:
        fail(422, "policy_effective_order", "La nueva revisión debe seguir la vigencia de la anterior.")
    if data.original_document_id:
        actor.require("ap.read")
        document = get_document(db, actor, data.original_document_id)
        if document["supplier_id"] or document["kind"] == "INVOICE":
            fail(422, "policy_document_scope", "Usá un original interno asociado a conocimiento.")
    identifier = head["id"] if head else uuid4()
    revision = data.revision + 1
    fingerprint = digest(data.model_dump(mode="json"))
    run(db, """INSERT INTO ai_knowledge(org_id,id,revision,code,title,scope,valid_from,valid_until,withdrawn,
              original_document_id,digest,actor_id,rule_key,rule_value)
              VALUES(:org,:id,:revision,:code,:title,:scope,:valid_from,:valid_until,:withdrawn,
                     :document,:digest,:actor,:rule_key,:rule_value)""",
        **args, id=identifier, revision=revision, title=data.title, scope=data.scope, valid_from=data.valid_from,
        valid_until=data.valid_until, withdrawn=data.withdrawn, document=data.original_document_id,
        digest=fingerprint, rule_key=data.rule_key, rule_value=data.rule_value)
    for position, passage in enumerate(data.passages, 1):
        run(db, """INSERT INTO ai_passages(org_id,id,source_id,source_revision,position,heading,body)
                   VALUES(:org,:id,:source,:revision,:position,:heading,:body)""",
            org=actor.org_id, id=uuid4(), source=identifier, revision=revision, position=position,
            heading=passage.heading, body=passage.body)
    audit(db, actor, "ai.policy.publish", "ai_policy", identifier,
          metadata={"revision": revision, "digest": fingerprint})
    return policy_view(db, actor, identifier, revision)


def list_policies(db, actor, limit, offset):
    data = rows(db, f"""SELECT {FIELDS} FROM ai_knowledge k WHERE k.org_id=:org AND {VISIBLE}
                       AND {CURRENT} ORDER BY k.code,k.revision DESC LIMIT :limit OFFSET :offset""",
                **source_access(actor), limit=limit + 1, offset=offset)
    return paged(data, limit, offset)


def citation(row):
    return Citation(id=row["passage_id"], kind="policy", resource_id=row["source_id"],
                    revision=row["source_revision"], digest=row["digest"], title=row["title"] + " · " + row["heading"],
                    passage=row["body"])


def can_display(db, actor, identifier):
    args = {**source_access(actor), "id": identifier}
    result = one(db, f"""SELECT p.id AS passage_id,p.source_id,p.source_revision,p.heading,p.body,
         k.digest,k.title,({LIVE}) AS live FROM ai_passages p JOIN ai_knowledge k
         ON k.org_id=p.org_id AND k.id=p.source_id AND k.revision=p.source_revision
         WHERE p.org_id=:org AND p.id=:id AND {VISIBLE} AND {CURRENT}""", **args)
    if not result:
        fail(404, "passage_not_found", "La referencia ya no está disponible.")
    if not result["live"]:
        fail(410, "policy_expired", "La política citada ya no está vigente.")
    return citation(result)


def search(db, actor, query, limit=5):
    result = rows(db, f"""WITH terms AS (
           SELECT to_tsquery('simple',string_agg(quote_literal(word),' & ')) AS q
           FROM unnest(tsvector_to_array(to_tsvector('spanish',:query))) AS word
        ), scoped AS (
           SELECT p.id AS passage_id,p.source_id,p.source_revision,p.position,p.heading,p.body,
                  k.digest,k.title,k.code,k.rule_key,k.rule_value,({LIVE}) AS live,
                  ts_rank_cd(p.tokens,terms.q) AS rank
           FROM ai_passages p JOIN ai_knowledge k
             ON k.org_id=p.org_id AND k.id=p.source_id AND k.revision=p.source_revision CROSS JOIN terms
           WHERE k.org_id=:org AND {VISIBLE} AND {CURRENT}
             AND (p.tokens @@ terms.q OR k.code=upper(trim(:query)))
        ), conflicts AS (
           SELECT rule_key FROM scoped WHERE live AND rule_key IS NOT NULL
           GROUP BY rule_key HAVING count(DISTINCT rule_value)>1
        )
        SELECT scoped.*,EXISTS(SELECT 1 FROM conflicts) AS conflict FROM scoped
        ORDER BY live DESC,rank DESC NULLS LAST,code,position LIMIT :limit""",
        **source_access(actor), query=query, limit=limit)
    eligible = [row for row in result if row["live"]]
    if not eligible:
        return Retrieval(state="EXPIRED" if result else "INSUFFICIENT", evidence=[],
                         limitations=["No se encontró una cláusula vigente que cubra los términos consultados."])
    return Retrieval(state="CONFLICT" if eligible[0]["conflict"] else "EVIDENCE",
                     evidence=[citation(row) for row in eligible],
                     facts={"policy_codes": sorted({row["code"] for row in eligible})},
                     limitations=["Coincidencia léxica en cláusulas autorizadas. La interpretación requiere revisión."])
