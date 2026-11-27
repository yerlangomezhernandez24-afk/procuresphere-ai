import hashlib
import hmac
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from threading import BoundedSemaphore
from typing import Annotated, Literal
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, Header, Request, Response, Security
from fastapi.security import APIKeyCookie
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.orm import Session

from .core import Actor, fail, one, rows, run
from .db import Enterprise

COOKIE = "procure_session"
SESSION_AGE = 8 * 3600
HASHER = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=2)
DUMMY = HASHER.hash(secrets.token_urlsafe(32))
LOGIN_SLOTS = BoundedSemaphore(4)
Email = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=254,
                                        pattern=r"^[A-Za-z0-9.!_+%-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Password = Annotated[str, StringConstraints(min_length=16, max_length=128)]


class APIModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginData(APIModel):
    email: Email
    password: Annotated[str, Field(min_length=1, max_length=128)]


class OrganizationView(APIModel):
    id: UUID
    slug: str
    name: str
    roles: list[str]


class IdentityView(APIModel):
    id: UUID
    name: str
    email: str
    active_organization: UUID | None
    organizations: list[OrganizationView]
    permissions: list[str]
    csrf_token: str
    principal_kind: Literal['internal', 'supplier']
    supplier_id: UUID | None = None


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf_for(token: str) -> str:
    return hmac.new(token.encode(), b"procuresphere:csrf:v1", hashlib.sha256).hexdigest()


def enterprise(request: Request) -> Enterprise:
    return request.app.state.enterprise


def get_session(request: Request) -> Iterator[Session]:
    with enterprise(request).sessions.begin() as db:
        yield db


DB = Annotated[Session, Depends(get_session, scope="function")]
SessionCookie = Annotated[str | None, Security(APIKeyCookie(name=COOKIE, auto_error=False))]
OrganizationHeader = Annotated[str | None, Header(alias="X-Organization-ID", description="UUID de una membresía activa.")]
CsrfHeader = Annotated[str | None, Header(alias="X-CSRF-Token", description="Token de /auth/me para escrituras.")]


def token_of(token: SessionCookie) -> str:
    if not token or not 40 <= len(token) <= 60 or not token.isascii():
        fail(401, "unauthenticated", "Iniciá sesión para continuar.")
    return token


SessionToken = Annotated[str, Depends(token_of)]


def lock_session(db: Session, token: str, *, shared: bool = False) -> None:
    statement = "SELECT pg_advisory_xact_lock_shared(hashtextextended(:scope,0))" if shared else (
        "SELECT pg_advisory_xact_lock(hashtextextended(:scope,0))"
    )
    run(db, statement, scope="session:" + digest(token))


def authenticated(request: Request, db: Session, token: str, csrf: str | None = None, *, lock=False):
    if lock:
        lock_session(db, token, shared=True)
    identity = one(db, """
        SELECT u.id, u.name, u.email, u.principal_kind
        FROM auth_sessions s JOIN users u ON u.id = s.user_id
        WHERE s.token_hash = :hash AND s.expires_at > now() AND u.active
    """, hash=digest(token))
    if identity is None:
        fail(401, "unauthenticated", "La sesión expiró o ya no está disponible.")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        supplied = csrf or ""
        if len(supplied) != 64 or not supplied.isascii() or not hmac.compare_digest(supplied, csrf_for(token)):
            fail(403, "csrf_invalid", "La protección de la sesión requiere volver a cargar la página.")
    return identity, token


def memberships(db: Session, user_id: UUID, *, supplier: bool = False):
    if supplier:
        return rows(db, """
            SELECT o.id,o.slug,o.name,ARRAY['supplier'] AS roles,NULL AS department_id,m.supplier_id
            FROM supplier_memberships m JOIN organizations o ON o.id=m.org_id
            WHERE m.user_id=:user AND m.active ORDER BY o.slug
        """, user=user_id)
    return rows(db, """
        SELECT o.id, o.slug, o.name, m.roles, m.department_id
        FROM memberships m JOIN organizations o ON o.id = m.org_id
        WHERE m.user_id = :user AND m.active ORDER BY o.slug
    """, user=user_id)


def choose_org(available: list[dict], requested: str | None):
    if requested is None:
        return available[0] if available else None
    try:
        org_id = UUID(requested)
    except ValueError:
        fail(403, "organization_forbidden", "La organización solicitada no está autorizada.")
    for org in available:
        if org["id"] == org_id:
            return org
    fail(403, "organization_forbidden", "La organización solicitada no está autorizada.")


def actor_from(org: dict, user: UUID, request: Request) -> Actor:
    return Actor(user, org["id"], tuple(org["roles"]), org["department_id"], request.state.request_id, org.get("supplier_id"))


def scoped_actor(request: Request, db: DB, token: str, requested: str | None, csrf: str | None, supplier: bool):
    writing = request.method not in {"GET", "HEAD", "OPTIONS"}
    identity, _ = authenticated(request, db, token, csrf, lock=writing)
    if identity["principal_kind"] != ("supplier" if supplier else "internal"):
        fail(403, "forbidden", "La identidad no tiene acceso a este tipo de ruta.")
    org = choose_org(memberships(db, identity["id"], supplier=supplier), requested)
    if org is None:
        fail(403, "membership_required", "La cuenta requiere una membresía activa.")
    if writing:
        table = "supplier_memberships" if supplier else "memberships"
        columns = "supplier_id" if supplier else "roles,department_id"
        current = one(db, f"""SELECT {columns} FROM {table} WHERE org_id=:org AND user_id=:user AND active FOR SHARE""",
                      org=org["id"], user=identity["id"])
        if current is None:
            fail(403, "membership_required", "La cuenta requiere una membresía activa.")
        org = {**org, **current}
    return actor_from(org, identity["id"], request)


def current_actor(request: Request, db: DB, token: SessionToken,
                  organization: OrganizationHeader = None, csrf: CsrfHeader = None) -> Actor:
    return scoped_actor(request, db, token, organization, csrf, False)


Principal = Annotated[Actor, Depends(current_actor)]


def current_supplier(request: Request, db: DB, token: SessionToken,
                     organization: OrganizationHeader = None, csrf: CsrfHeader = None) -> Actor:
    return scoped_actor(request, db, token, organization, csrf, True)


SupplierPrincipal = Annotated[Actor, Depends(current_supplier)]


def identity_view(request: Request, db: Session, identity, token: str) -> IdentityView:
    available = memberships(db, identity["id"], supplier=identity["principal_kind"] == "supplier")
    org = choose_org(available, request.headers.get("x-organization-id"))
    permissions = actor_from(org, identity["id"], request).permissions if org else set()
    return IdentityView(
        **dict(identity), active_organization=org["id"] if org else None, permissions=sorted(permissions),
        organizations=[OrganizationView(id=o["id"], slug=o["slug"], name=o["name"], roles=o["roles"]) for o in available],
        csrf_token=csrf_for(token), supplier_id=org.get("supplier_id") if org else None,
    )


def allow_login(service: Enterprise, email: str, address: str) -> bool:
    counters = [("addr:" + digest(address), 60, 60), ("user:" + digest(email), 300, 8)]
    allowed = True
    with service.sessions.begin() as db:
        for key, seconds, limit in counters:
            current = run(db, """
                INSERT INTO login_attempts(bucket, window_started, attempts)
                VALUES (:key, now(), 1)
                ON CONFLICT(bucket) DO UPDATE SET
                    attempts = CASE WHEN login_attempts.window_started <=
                        now() - make_interval(secs => :seconds) THEN 1
                        ELSE least(login_attempts.attempts + 1, :limit + 1) END,
                    window_started = CASE WHEN login_attempts.window_started <=
                        now() - make_interval(secs => :seconds) THEN now()
                        ELSE login_attempts.window_started END
                RETURNING attempts
            """, key=key, seconds=seconds, limit=limit).scalar_one()
            allowed = allowed and current <= limit
    return allowed


router = APIRouter(tags=["identity"])


@router.post("/auth/login")
def login(data: LoginData, request: Request, response: Response, db: DB) -> IdentityView:
    if request.headers.get("x-procure-login") != "1":
        fail(403, "login_origin_required", "Iniciá sesión desde la aplicación.")
    service = enterprise(request)
    if not LOGIN_SLOTS.acquire(blocking=False):
        fail(429, "login_throttled", "Demasiados intentos. Esperá un momento.")
    try:
        if not allow_login(service, data.email, request.client.host if request.client else "local"):
            fail(429, "login_throttled", "Demasiados intentos. Esperá antes de intentar de nuevo.")
        account = one(db, "SELECT id, name, email, active, password_hash, principal_kind FROM users WHERE email = :email", email=data.email)
        try:
            valid = HASHER.verify(account["password_hash"] if account else DUMMY, data.password)
        except (VerificationError, InvalidHashError):
            valid = False
        if not valid or account is None or not account["active"]:
            fail(401, "invalid_credentials", "El correo o la contraseña no son válidos.")
        old = request.cookies.get(COOKIE, "")
        if 40 <= len(old) <= 60 and old.isascii():
            lock_session(db,old)
            run(db, "DELETE FROM auth_sessions WHERE token_hash = :hash AND user_id = :user",
                hash=digest(old), user=account["id"])
        token = secrets.token_urlsafe(32)
        run(db, "INSERT INTO auth_sessions VALUES (:hash, :user, :expires)",
            hash=digest(token), user=account["id"], expires=datetime.now(UTC) + timedelta(seconds=SESSION_AGE))
        response.set_cookie(COOKIE, token, max_age=SESSION_AGE, httponly=True, samesite="strict",
                            secure=service.secure_cookie, path="/api/v1")
        public = {key: account[key] for key in ("id", "name", "email", "principal_kind")}
        return identity_view(request, db, public, token)
    finally:
        LOGIN_SLOTS.release()


@router.get("/auth/me")
def me(request: Request, db: DB, token: SessionToken) -> IdentityView:
    identity, _ = authenticated(request, db, token)
    return identity_view(request, db, identity, token)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: DB, token: SessionToken, csrf: CsrfHeader = None) -> None:
    lock_session(db,token)
    authenticated(request, db, token, csrf)
    run(db, "DELETE FROM auth_sessions WHERE token_hash = :hash", hash=digest(token))
    response.delete_cookie(COOKIE, path="/api/v1", secure=enterprise(request).secure_cookie,
                           httponly=True, samesite="strict")


@router.get("/organizations")
def organizations(request: Request, db: DB, token: SessionToken) -> list[OrganizationView]:
    identity, _ = authenticated(request, db, token)
    return [OrganizationView(id=o["id"], slug=o["slug"], name=o["name"], roles=o["roles"])
            for o in memberships(db, identity["id"], supplier=identity["principal_kind"] == "supplier")]

