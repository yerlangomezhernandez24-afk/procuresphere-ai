import json
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import Header
from pydantic import StringConstraints
from sqlalchemy.orm import Session

from ..enterprise.auth import APIModel, digest
from ..enterprise.contracts import Reason, Version
from ..enterprise.core import Actor, fail, one, run

Key = Annotated[str, Header(min_length=8, max_length=128, pattern=r"^[a-zA-Z0-9_.:-]+$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
Notes = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
Record = dict[str, Any]


class Command(APIModel):
    version: Version
    reason: Reason | None = None


class Mutation(APIModel):
    id: UUID
    state: str
    version: int
    receipt_id: UUID | None = None
    correlation_id: UUID | None = None


class Page(APIModel):
    items: list[Record]
    next_offset: int | None


def public(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (UUID, date, datetime)):
        return str(value) if isinstance(value, UUID) else value.isoformat()
    if isinstance(value, (list, tuple)):
        return [public(item) for item in value]
    if hasattr(value, "items"):
        return {key: public(item) for key, item in value.items()}
    return value


def packed(value) -> str:
    return json.dumps(public(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def money(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def paged(result: list, limit: int, offset: int) -> Record:
    return {"items": public(result[:limit]), "next_offset": offset + limit if len(result) > limit else None}


def idem_args(actor: Actor, operation: str, resource: UUID, key: str, data: APIModel) -> dict:
    return {**actor.bindings(), "op": operation, "resource": resource, "key": digest(key),
            "fingerprint": digest(packed(data.model_dump(mode="json"))), "correlation": actor.correlation}


def replay(db: Session, args: dict) -> Mutation | None:
    saved = one(db, """
        SELECT result,fingerprint FROM procurement_idempotency
        WHERE org_id=:org AND actor_id=:actor AND operation=:op AND resource_id=:resource AND key_hash=:key
    """, **args)
    if saved is None:
        return None
    if saved["fingerprint"] != args["fingerprint"]:
        fail(409, "idempotency_conflict", "La clave ya se utilizó con contenido diferente.")
    return Mutation.model_validate(saved["result"])


def save_result(db: Session, args: dict, result: Mutation) -> Mutation:
    result = result.model_copy(update={"correlation_id": args["correlation"]})
    run(db, """
        INSERT INTO procurement_idempotency
          (org_id,actor_id,operation,resource_id,key_hash,fingerprint,result)
        VALUES (:org,:actor,:op,:resource,:key,:fingerprint,CAST(:result AS jsonb))
    """, **args, result=result.model_dump_json())
    return result


def require_state(current: str, allowed: set[str]) -> None:
    if current not in allowed:
        fail(409, "invalid_state_transition", "El estado actual no permite esa operación.")


def different(first: UUID, second: UUID, message: str) -> None:
    if first == second:
        fail(403, "separation_of_duties", message)
