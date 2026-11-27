from hashlib import sha256
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from ..automation.access import active_actor
from ..enterprise.auth import DB, Principal
from ..enterprise.core import fail, one, rows, run
from ..sourcing.common import Key, packed, paged, public
from . import decisions, extract, metrics, process
from .contracts import (
    AnalyticalView,
    Event,
    Export,
    Filters,
    Page,
    Perspective,
    Policy,
    PolicyInput,
    ReportInput,
    Scenario,
    ScenarioInput,
    Snapshot,
    SnapshotDetail,
)

router = APIRouter(prefix="/analytics", tags=["Analítica empresarial"])
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0, le=40000)]
FilterText = Annotated[str | None, Query(max_length=100)]
HEAD = "org_id,id,created_at,schema_version,filters,digest"
SCENARIO = "id,snapshot_id,created_at,parameters,result"
EXPORT = "id,snapshot_id,created_at,kind,format,digest,octet_length(content) AS size"
MAX_SNAPSHOT_BYTES = 12582912


def digest(value):
    return sha256(packed(value).encode()).hexdigest()


def snapshot(db, actor, identifier):
    actor.require("analytics.read")
    item = one(db, f"SELECT {HEAD},payload FROM analytics_snapshots WHERE org_id=:org AND id=:id",
               org=actor.org_id, id=identifier)
    if item is None:
        fail(404, "analytics_snapshot_not_found", "El snapshot no está disponible.")
    if item["schema_version"] != extract.SCHEMA_VERSION or digest(item["payload"]) != item["digest"]:
        fail(409, "analytics_snapshot_integrity", "El manifiesto del snapshot no coincide.")
    return item


def summary(item):
    return SnapshotDetail(**{key: item[key] for key in HEAD.split(",")},
                          **{key: item["payload"][key] for key in ("counts", "sources", "warnings")})


def data_for(item):
    return item["payload"]["data"], item["payload"]["events"], item["payload"]["captured_at"]


def envelope(item, result):
    return AnalyticalView(snapshot_id=item["id"], filters=item["filters"], captured_at=item["created_at"], result=public(result))


def population(item, perspective, *, state=None, variant=None):
    data, events, _ = data_for(item)
    return [case for case in process.cases(data, events, perspective)
            if (not state or case["state"] == state) and (not variant or case["variant"] == variant)]


def timeline_rows(item, perspective, state, variant):
    cohort = population(item, perspective, state=state, variant=variant)
    return [{**{key: value for key, value in case.items() if key not in {"events", "sequence"}},
             "event_count": len(case["events"])} for case in cohort]


@router.get("/metrics")
def registry(actor: Principal) -> list[dict]:
    actor.require("analytics.read")
    return metrics.definitions()


@router.get("/perspectives")
def perspectives(actor: Principal) -> list[dict]:
    actor.require("analytics.read")
    return [{"id": key, "title": value["title"], "boundary": value["boundary"], "anchor": value["anchor"]}
            for key, value in process.PERSPECTIVES.items()]


@router.get("/dimensions")
def dimensions(db: DB, actor: Principal) -> dict:
    actor.require("analytics.read")
    args = {"org": actor.org_id}
    return {"departments": rows(db, "SELECT id,name FROM departments WHERE org_id=:org ORDER BY name LIMIT 100", **args),
            "suppliers": rows(db, "SELECT id,trade_name AS name FROM suppliers WHERE org_id=:org ORDER BY trade_name LIMIT 100", **args),
            "categories": [item["category"] for item in rows(
                db, "SELECT DISTINCT category FROM rfqs WHERE org_id=:org ORDER BY category LIMIT 100", **args)],
            "currencies": [item["currency"] for item in rows(
                db, "SELECT DISTINCT currency FROM budgets WHERE org_id=:org ORDER BY currency", **args)]}


@router.get("/snapshots")
def list_snapshots(db: DB, actor: Principal, limit: Limit = 20, offset: Offset = 0) -> Page[Snapshot]:
    actor.require("analytics.read")
    items = rows(db, f"""SELECT {HEAD} FROM analytics_snapshots WHERE org_id=:org
        ORDER BY created_at DESC,id DESC LIMIT :limit OFFSET :offset""", org=actor.org_id, limit=limit+1, offset=offset)
    return paged(items, limit, offset)


@router.post("/snapshots", status_code=201)
def capture(filters: Filters, request: Request, actor: Principal, idempotency_key: Key) -> SnapshotDetail:
    actor.require("analytics.write")
    engine = request.app.state.enterprise.engine
    criteria = filters.model_dump(mode="json")
    try:
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection, Session(bind=connection) as db, db.begin():
            authorized = active_actor(db, actor.org_id, actor.user_id, actor.correlation)
            authorized.require("analytics.write")
            args = {**authorized.bindings(), "key": digest(idempotency_key)}
            run(db, "SET LOCAL statement_timeout = '8s'")
            existing = one(db, f"""SELECT {HEAD},payload FROM analytics_snapshots
                WHERE org_id=:org AND created_by=:actor AND request_key=:key""", **args)
            if existing:
                if existing["filters"] != criteria:
                    fail(409, "idempotency_conflict", "La clave corresponde a otros filtros.")
                return summary(existing)
            captured, data, raw_audit, raw_workflow = extract.read(db, actor.org_id, filters)
            events, quality = process.canonical(data, raw_audit, raw_workflow)
            payload = {"schema_version": extract.SCHEMA_VERSION, "data": data, "events": events, "quality": quality,
                       "captured_at": captured.isoformat(), "org_id": str(actor.org_id), "filters": criteria,
                       "counts": {**{k: len(v) for k, v in data.items()}, "events": len(events)},
                       "sources": extract.SOURCES,
                       "warnings": ["Cohorte por fecha de registro de solicitud en UTC. Incluye el estado al momento de captura.",
                                    "Presupuestos por vigencia solapada, departamento y moneda."] + (
                                        ["Proveedor, categoría y estado de solicitud no se aplican a los saldos presupuestarios."]
                                        if filters.supplier or filters.category or filters.status else [])}
            serialized = packed(payload)
            if len(serialized.encode()) > MAX_SNAPSHOT_BYTES:
                fail(422, "analytics_snapshot_limit", "Reducí la población del snapshot para mantener el límite local.")
            item = one(db, f"""INSERT INTO analytics_snapshots(org_id,id,created_by,created_at,schema_version,
                          request_key,filters,payload,digest)
                   VALUES(:org,:id,:actor,:captured,:version,:key,CAST(:filters AS jsonb),CAST(:payload AS jsonb),:digest)
                   RETURNING {HEAD},payload""", **args, id=uuid4(), captured=captured, version=extract.SCHEMA_VERSION,
                       filters=packed(criteria), payload=serialized, digest=sha256(serialized.encode()).hexdigest())
            return summary(item)
    except DBAPIError as exc:
        code = getattr(exc.orig, "sqlstate", None)
        if code in {"40001", "23505", "57014"}:
            fail(409, "analytics_capture_retry", "La lectura excedió el límite o coincidió con otra captura. Reintentá con la misma clave.")
        raise


@router.get("/snapshots/{identifier}")
def inspect_snapshot(identifier: UUID, db: DB, actor: Principal) -> SnapshotDetail:
    return summary(snapshot(db, actor, identifier))


@router.get("/snapshots/{identifier}/overview")
def overview(identifier: UUID, db: DB, actor: Principal) -> AnalyticalView:
    item = snapshot(db, actor, identifier)
    data, events, captured = data_for(item)
    return envelope(item, metrics.overview(data, events, metrics.sla(data, events, captured)))


@router.get("/snapshots/{identifier}/spend")
def spend(identifier: UUID, db: DB, actor: Principal) -> AnalyticalView:
    item = snapshot(db, actor, identifier)
    return envelope(item, metrics.finance(item["payload"]["data"]))


@router.get("/snapshots/{identifier}/suppliers")
def suppliers(identifier: UUID, db: DB, actor: Principal) -> AnalyticalView:
    item = snapshot(db, actor, identifier)
    data, events, _ = data_for(item)
    return envelope(item, {"rows": metrics.performance(data, events)})


@router.get("/snapshots/{identifier}/events")
def events(identifier: UUID, db: DB, actor: Principal, limit: Limit = 50, offset: Offset = 0) -> Page[Event]:
    trace = snapshot(db, actor, identifier)["payload"]["events"]
    return paged(trace[offset:offset+limit+1], limit, offset)


@router.get("/snapshots/{identifier}/process")
def graph(identifier: UUID, db: DB, actor: Principal, perspective: Perspective = "source_to_pay",
          state: FilterText = None, variant: FilterText = None) -> AnalyticalView:
    item = snapshot(db, actor, identifier)
    return envelope(item, process.discover(population(item, perspective, state=state, variant=variant)))


@router.get("/snapshots/{identifier}/cases")
def cases(identifier: UUID, db: DB, actor: Principal, perspective: Perspective = "source_to_pay",
          state: FilterText = None, variant: FilterText = None, limit: Limit = 50, offset: Offset = 0) -> Page[dict]:
    item = snapshot(db, actor, identifier)
    records = timeline_rows(item, perspective, state, variant)
    return paged(records[offset:offset+limit+1], limit, offset)


@router.get("/snapshots/{identifier}/cases/{case_id}")
def case(identifier: UUID, case_id: UUID, db: DB, actor: Principal, perspective: Perspective = "source_to_pay") -> AnalyticalView:
    item = snapshot(db, actor, identifier)
    for record in population(item, perspective):
        if record["id"] == str(case_id):
            return envelope(item, record)
    fail(404, "analytics_case_not_found", "El caso no existe en la perspectiva y snapshot indicados.")


@router.get("/snapshots/{identifier}/lineage/{kind}/{resource}")
def lineage(identifier: UUID, kind: str, resource: UUID, db: DB, actor: Principal) -> AnalyticalView:
    item = snapshot(db, actor, identifier)
    data, trace, _ = data_for(item)
    level = {"request": "requests", "order": "orders", "receipt": "receipts", "invoice": "invoices",
             "exception": "exceptions", "document": "documents", "budget": "budgets", "workflow": "workflows",
             "rfq": "rfqs", "supplier": "suppliers"}
    source = level.get(kind)
    if source:
        for record in data[source]:
            if record["id"] == str(resource):
                return envelope(item, {"source": extract.SOURCES.get(source, "suppliers"), "record": record, "digest": item["digest"],
                                       "events": [event for event in trace if event["objects"].get(kind) == str(resource)]})
    fail(404, "analytics_lineage_not_found", "El recurso no forma parte del snapshot autorizado.")


@router.get("/snapshots/{identifier}/quality")
def quality(identifier: UUID, db: DB, actor: Principal, perspective: Perspective = "source_to_pay") -> AnalyticalView:
    item = snapshot(db, actor, identifier)
    cases_seen = population(item, perspective)
    return envelope(item, {**item["payload"]["quality"], "counts": item["payload"]["counts"],
                           "complete": sum(row["complete"] for row in cases_seen),
                           "incomplete": sum(not row["complete"] for row in cases_seen),
                           "without_events": sum(not row["events"] for row in cases_seen)})


@router.get("/snapshots/{identifier}/conformance")
def conformance(identifier: UUID, db: DB, actor: Principal, perspective: Perspective = "source_to_pay") -> AnalyticalView:
    item = snapshot(db, actor, identifier)
    return envelope(item, {"rows": decisions.conformance(population(item, perspective), perspective),
                           "scope": "Reglas de secuencia y cobertura observada"})


@router.get("/snapshots/{identifier}/sla")
def snapshot_sla(identifier: UUID, db: DB, actor: Principal) -> AnalyticalView:
    item = snapshot(db, actor, identifier)
    return envelope(item, metrics.sla(*data_for(item)))


@router.get("/snapshots/{identifier}/recommendations")
def recommendations(identifier: UUID, db: DB, actor: Principal, perspective: Perspective = "source_to_pay") -> AnalyticalView:
    item = snapshot(db, actor, identifier)
    data, _, captured = data_for(item)
    return envelope(item, {"rows": decisions.recommendations(
        data, process.discover(population(item, perspective)), captured, identifier)})


@router.get("/sla/policies")
def policies(db: DB, actor: Principal) -> list[Policy]:
    actor.require("analytics.read")
    return rows(db, """SELECT key,version,target_minutes,created_at FROM analytics_sla_policies
                   WHERE org_id=:org ORDER BY key,version DESC""", org=actor.org_id)


@router.post("/sla/policies", status_code=201)
def set_policy(policy: PolicyInput, db: DB, actor: Principal) -> Policy:
    actor.require("analytics.write")
    args = {"org": actor.org_id, **policy.model_dump()}
    run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:lock,0))", lock=f"analytics:policy:{actor.org_id}:{policy.key}")
    previous = one(db, "SELECT coalesce(max(version),0) AS version FROM analytics_sla_policies WHERE org_id=:org AND key=:key", **args)
    if previous["version"] != policy.version:
        fail(409, "analytics_policy_version", "La política cambió. Volvé a cargar su versión.")
    return one(db, """INSERT INTO analytics_sla_policies(org_id,key,version,target_minutes)
          VALUES(:org,:key,:version+1,:target_minutes) RETURNING key,version,target_minutes,created_at""", **args)


def command_args(db, actor, key):
    actor.require("analytics.write")
    hashed = digest(key)
    run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:lock,0))", lock=f"analytics:{actor.org_id}:{actor.user_id}:{hashed}")
    return {**actor.bindings(), "key": hashed}


@router.post("/scenarios", status_code=201)
def scenario(inputs: ScenarioInput, db: DB, actor: Principal, idempotency_key: Key) -> Scenario:
    args = command_args(db, actor, idempotency_key)
    parent = snapshot(db, actor, inputs.snapshot_id)
    params = inputs.model_dump(mode="json")
    previous = one(db, f"""SELECT {SCENARIO} FROM analytics_scenarios
        WHERE org_id=:org AND created_by=:actor AND request_key=:key""", **args)
    if previous:
        if previous["parameters"] != params:
            fail(409, "idempotency_conflict", "La clave corresponde a otro escenario.")
        return previous
    result = decisions.simulation(parent["payload"]["data"], inputs)
    return one(db, f"""INSERT INTO analytics_scenarios(org_id,id,snapshot_id,created_by,request_key,parameters,result)
        VALUES(:org,:id,:snapshot,:actor,:key,CAST(:inputs AS jsonb),CAST(:result AS jsonb))
        RETURNING {SCENARIO}""", **args, id=uuid4(), snapshot=inputs.snapshot_id, inputs=packed(params), result=packed(result))


@router.get("/snapshots/{identifier}/scenarios")
def scenarios(identifier: UUID, db: DB, actor: Principal, limit: Limit = 30, offset: Offset = 0) -> Page[Scenario]:
    snapshot(db, actor, identifier)
    result = rows(db, f"""SELECT {SCENARIO} FROM analytics_scenarios WHERE org_id=:org AND snapshot_id=:id
        ORDER BY created_at DESC,id DESC LIMIT :limit OFFSET :offset""", org=actor.org_id, id=identifier, limit=limit+1, offset=offset)
    return paged(result, limit, offset)


@router.post("/reports", status_code=201)
def create_report(inputs: ReportInput, db: DB, actor: Principal, idempotency_key: Key) -> Export:
    args = command_args(db, actor, idempotency_key)
    item = snapshot(db, actor, inputs.snapshot_id)
    request_hash = digest(inputs.model_dump(mode="json"))
    previous = one(db, f"""SELECT {EXPORT},request_digest FROM analytics_exports
        WHERE org_id=:org AND created_by=:actor AND request_key=:key""", **args)
    if previous:
        if previous["request_digest"] != request_hash:
            fail(409, "idempotency_conflict", "La clave corresponde a otro informe.")
        return {key: value for key, value in previous.items() if key != "request_digest"}
    data, trace, captured = data_for(item)
    if inputs.kind == "scenario":
        result = one(db, f"SELECT {SCENARIO} FROM analytics_scenarios WHERE org_id=:org AND snapshot_id=:parent AND id=:id",
                     org=actor.org_id, parent=inputs.snapshot_id, id=inputs.scenario_id)
        if not result:
            fail(404, "analytics_scenario_not_found", "El escenario no pertenece a este snapshot.")
    elif inputs.kind == "supplier":
        result = {"suppliers": metrics.performance(data, trace)}
    elif inputs.kind == "process":
        result = process.discover(population(item, inputs.perspective))
    elif inputs.kind == "quality":
        result = item["payload"]["quality"]
    elif inputs.kind in {"spend", "budget"}:
        financial = metrics.finance(data)
        result = financial if inputs.kind == "spend" else {"budgets": financial["budgets"], "budget_rows": financial["budget_rows"]}
    else:
        clocks = metrics.sla(data, trace, captured)
        result = clocks if inputs.kind == "sla" else metrics.overview(data, trace, clocks)
    created = one(db, "SELECT clock_timestamp() AS created")["created"]
    raw = decisions.render({
        "organization": str(actor.org_id), "snapshot": str(inputs.snapshot_id), "manifest": item["digest"], "type": inputs.kind,
        "generated_at": created.isoformat(), "filters": item["filters"], "captured_at": captured,
        "coverage": item["payload"]["counts"], "limits": item["payload"]["warnings"],
        "definitions": metrics.definitions(), **dict(result),
    }, inputs.format)
    return one(db, f"""INSERT INTO analytics_exports(org_id,id,snapshot_id,created_by,created_at,request_key,
            request_digest,kind,format,content,digest)
        VALUES(:org,:id,:snapshot,:actor,:created,:key,:request_hash,:kind,:format,:bytes,:digest)
        RETURNING {EXPORT}""", **args, id=uuid4(), snapshot=inputs.snapshot_id, created=created, request_hash=request_hash,
               kind=inputs.kind, format=inputs.format, bytes=raw, digest=sha256(raw).hexdigest())


@router.get("/exports")
def exports(db: DB, actor: Principal, limit: Limit = 30, offset: Offset = 0) -> Page[Export]:
    actor.require("analytics.read")
    result = rows(db, f"""SELECT {EXPORT} FROM analytics_exports WHERE org_id=:org
           ORDER BY created_at DESC,id DESC LIMIT :limit OFFSET :offset""", org=actor.org_id, limit=limit+1, offset=offset)
    return paged(result, limit, offset)


@router.get("/exports/{identifier}/file")
def download(identifier: UUID, db: DB, actor: Principal) -> Response:
    actor.require("analytics.read")
    item = one(db, "SELECT format,content,digest FROM analytics_exports WHERE org_id=:org AND id=:id",
               org=actor.org_id, id=identifier)
    if not item:
        fail(404, "analytics_export_not_found", "La exportación no está disponible.")
    if sha256(item["content"]).hexdigest() != item["digest"]:
        fail(409, "analytics_export_integrity", "La exportación no coincide con su huella.")
    fmt = item["format"]
    return Response(item["content"], media_type="text/csv; charset=utf-8" if fmt == "csv" else "application/json",
                    headers={"Content-Disposition": f'attachment; filename="procuresphere-{identifier}.{fmt}"',
                             "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
