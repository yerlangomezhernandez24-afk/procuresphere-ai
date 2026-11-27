import json
import logging
import os
import sqlite3
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .analytics import router as analytics
from .automation import router as automation
from .automation.limits import WorkflowBodyLimit
from .enterprise import auth, budgets, organization, requisitions
from .enterprise.db import Enterprise
from .enterprise.workflow_store import TenantWorkflows
from .integration import corrections
from .integration import router as integration
from .intelligence import router as intelligence
from .payables import documents, invoices, matching, review
from .sourcing import awards, dashboard, orders, portal, receiving, rfqs, suppliers
from .workflows.contracts import (
    ErrorResponse,
    Graph,
    Validation,
    Workflow,
    WorkflowPage,
    WorkflowUpdate,
    WorkflowWrite,
)
from .workflows.repository import CURRENT_SCHEMA, StaleRevision, WorkflowRepository
from .workflows.validation import validate_graph

VERSION = "1.0.0-rc.1"
LEGACY_VERSION = "0.1.0"
LOGGER = logging.getLogger("uvicorn.error")
DEFAULT_DB = Path(__file__).resolve().parents[2] / ".runtime" / "procuresphere.sqlite3"
PREFIX = "/api/v1"
INPUT_ERROR = {422: {"model": ErrorResponse, "description": "Contrato o grafo inválido."}}
WRITE_ERRORS = {
    **INPUT_ERROR,
    403: {"model": ErrorResponse, "description": "Origen de escritura inválido."},
    415: {"model": ErrorResponse, "description": "Se requiere application/json."},
}
NOT_FOUND = {404: {"model": ErrorResponse, "description": "Workflow inexistente."}}


@dataclass(frozen=True)
class Settings:
    database: Path
    postgres: str | None = None
    legacy: bool = True
    secure_cookie: bool = False
    automation: bool = False
    ai: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            Path(os.environ.get("PROCURE_DB", str(DEFAULT_DB))),
            postgres=os.environ.get("PROCURE_DATABASE_URL"),
            legacy=os.environ.get("PROCURE_MODE") == "legacy",
            secure_cookie=os.environ.get("PROCURE_COOKIE_SECURE") == "1",
            automation=os.environ.get("PROCURE_AUTOMATION") == "1",
            ai=os.environ.get("PROCURE_AI") == "1",
        )


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings.from_env()
    postgres = Enterprise(config.postgres, secure_cookie=config.secure_cookie) if config.postgres else None
    store = WorkflowRepository(config.database)
    version = VERSION if postgres else LEGACY_VERSION

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if postgres:
            schema = postgres.check()
        else:
            if not config.legacy:
                raise RuntimeError("Configurá PostgreSQL con los scripts locales de ProcureSphere.")
            store.initialize()
            schema = CURRENT_SCHEMA
        LOGGER.info(json.dumps({"event": "database_ready", "schema": schema}))
        try:
            yield
        finally:
            if postgres:
                postgres.engine.dispose()

    api = FastAPI(
        title="ProcureSphere AI",
        version=version,
        description="API local de compras, conciliación y automatización empresarial.",
        docs_url=f"{PREFIX}/docs",
        redoc_url=None,
        openapi_url=f"{PREFIX}/openapi.json",
        lifespan=lifespan,
    )
    api.state.enterprise = postgres
    api.state.automation_enabled = bool(postgres and config.automation)
    api.state.ai_enabled = bool(postgres and config.ai)
    api.add_middleware(WorkflowBodyLimit)
    api.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    router = APIRouter(prefix=PREFIX, responses={
        503: {"model": ErrorResponse, "description": "Persistencia o esquema temporalmente indisponible."},
    })

    @api.middleware("http")
    async def request_log(request: Request, call_next):
        request.state.request_id = uuid4()
        request_id = str(request.state.request_id)
        start = perf_counter()
        origin = request.headers.get("origin")
        writes = request.method in {"POST", "PUT", "PATCH", "DELETE"}
        media = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        upload = postgres and request.method == "POST" and request.url.path in {
            f"{PREFIX}/documents", f"{PREFIX}/supplier-portal/invoice-documents",
        }
        expected = "application/octet-stream" if upload else "application/json"
        if writes and origin and origin != str(request.base_url).rstrip("/"):
            response = JSONResponse(status_code=403, content={"detail": {
                "code": "invalid_origin", "message": "El origen debe coincidir con el de la aplicación.",
            }})
        elif (request.method in {"POST", "PUT"}
              and media != expected):
            response = JSONResponse(status_code=415, content={"detail": {
                "code": "binary_required" if upload else "json_required",
                "message": f"Enviá el cuerpo como {expected}.",
            }})
        else:
            response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        route = request.scope.get("route")
        LOGGER.info(json.dumps({
            "event": "http_request", "request_id": request_id, "method": request.method,
            "route": getattr(route, "path", "unmatched"), "status": response.status_code,
            "duration_ms": round((perf_counter() - start) * 1000, 1),
        }))
        return response

    @api.exception_handler(RequestValidationError)
    async def bad_input(_request: Request, exc: RequestValidationError):
        return JSONResponse(status_code=422, content={"detail": {
            "code": "invalid_input", "message": "Revisá los campos enviados.",
            "fields": [{"path": list(error["loc"]), "type": error["type"]} for error in exc.errors()],
        }})

    @api.exception_handler(DBAPIError)
    @api.exception_handler(sqlite3.OperationalError)
    async def storage_unavailable(_request: Request, exc: Exception):
        LOGGER.warning(json.dumps({"event": "database_unavailable", "error": type(exc).__name__}))
        return JSONResponse(status_code=503, content={"detail": {
            "code": "storage_unavailable", "message": "Persistencia no disponible. Intentá nuevamente.",
        }})

    @router.get("/health", tags=["system"])
    def health():
        if postgres:
            postgres.check()
        elif store.schema_version() != CURRENT_SCHEMA:
            raise HTTPException(503, {"code": "schema_unavailable", "message": "Esquema no disponible."})
        return {"status": "ok", "database": "ok"}

    @router.get("/status", tags=["system"])
    def status():
        enabled = api.state.automation_enabled
        return {"version": version, "mode": "controlled_local" if enabled else "design", "execution_enabled": enabled,
                "database": "PostgreSQL" if postgres else "SQLite",
                "schema_version": postgres.check() if postgres else store.schema_version(),
                "auth_required": postgres is not None}

    def legacy_workflow_store():
        return store

    def authenticated_workflow_store(db: auth.DB, actor: auth.Principal):
        return TenantWorkflows(db, actor)

    workflow_store = authenticated_workflow_store if postgres else legacy_workflow_store
    Repository = Annotated[WorkflowRepository | TenantWorkflows, Depends(workflow_store)]
    workflows = APIRouter(prefix="/workflows", tags=["workflows"])

    def require_savable_graph(data: WorkflowWrite) -> None:
        validation = validate_graph(data.graph)
        integrity_codes = {"duplicate_node_id", "duplicate_edge_id", "shared_id", "missing_reference"}
        integrity_error = any(issue.code in integrity_codes for issue in validation.issues)
        if integrity_error or (data.status == "ready" and not validation.valid):
            raise HTTPException(422, {
                "code": "invalid_graph", "validation": validation.model_dump(),
                "message": "Corregí los IDs o referencias del grafo." if integrity_error
                else "Corregí el grafo para marcarlo como listo.",
            })

    def require_existing(workflow: Workflow | None) -> Workflow:
        if workflow is None:
            raise HTTPException(404, {"code": "not_found", "message": "No se encontró el workflow."})
        return workflow

    @workflows.get("", responses=INPUT_ERROR)
    def list_workflows(repository: Repository, limit: Annotated[int, Query(ge=1, le=100)] = 40,
                       offset: Annotated[int, Query(ge=0, le=2_147_483_647)] = 0) -> WorkflowPage:
        return repository.list(limit, offset)

    @workflows.post("", status_code=201, responses=WRITE_ERRORS)
    def create_workflow(data: WorkflowWrite, repository: Repository) -> Workflow:
        require_savable_graph(data)
        return repository.create(data)

    @workflows.post("/validate", responses=WRITE_ERRORS)
    def validate(data: Graph, _repository: Repository) -> Validation:
        return validate_graph(data)

    @workflows.get("/{workflow_id}", responses={**INPUT_ERROR, **NOT_FOUND})
    def get_workflow(workflow_id: UUID, repository: Repository) -> Workflow:
        return require_existing(repository.get(workflow_id))

    @workflows.put("/{workflow_id}", responses={
        **WRITE_ERRORS, **NOT_FOUND,
        409: {"model": ErrorResponse, "description": "Revisión obsoleta."},
    })
    def update_workflow(workflow_id: UUID, data: WorkflowUpdate, repository: Repository) -> Workflow:
        require_savable_graph(data)
        try:
            return require_existing(repository.update(workflow_id, data))
        except StaleRevision as exc:
            raise HTTPException(409, {
                "code": "version_conflict", "current_version": exc.current_version,
                "message": "Existe una revisión más reciente. Volvé a abrir el flujo antes de editar.",
            }) from exc

    router.include_router(workflows)
    if postgres:
        business_errors = {
            **WRITE_ERRORS,
            401: {"model": ErrorResponse, "description": "Sesión ausente, expirada o credenciales inválidas."},
            404: {"model": ErrorResponse, "description": "Recurso fuera del ámbito o inexistente."},
            409: {"model": ErrorResponse, "description": "Conflicto de versión, política o saldo."},
        }
        for domain in (auth, organization, requisitions, budgets, suppliers, rfqs, portal, awards, orders, receiving,
                       dashboard, documents, invoices, matching, review, automation, intelligence, analytics, integration, corrections):
            router.include_router(domain.router, responses=business_errors)
        for portal_router in (orders.portal_orders, documents.portal, invoices.portal):
            router.include_router(portal_router, responses=business_errors)
    api.include_router(router)
    return api


app = create_app()

