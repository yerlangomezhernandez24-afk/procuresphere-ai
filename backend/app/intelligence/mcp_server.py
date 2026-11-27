import os
import secrets
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy.exc import DBAPIError

from ..automation.access import active_actor
from ..enterprise.auth import digest
from ..enterprise.core import fail, one, run
from ..enterprise.db import Enterprise, database_url
from ..sourcing.common import packed
from .contracts import Retrieval, Scope
from .tools import TOOLS, invoke


def grant(db, actor, session, data):
    invoke(db, actor, data.tool, data.scope)
    run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:scope,0))", scope=f"ai-mcp:{actor.org_id}:{actor.user_id}")
    existing = one(db, """SELECT count(*) AS count FROM ai_mcp_grants WHERE org_id=:org AND actor_id=:actor
                       AND expires_at>clock_timestamp() AND revoked_at IS NULL""", **actor.bindings())
    if existing["count"] >= 3:
        fail(429, "mcp_grant_limit", "Expiraron los cupos de credenciales temporales.")
    token = secrets.token_urlsafe(36)
    result = one(db, """INSERT INTO ai_mcp_grants(org_id,id,actor_id,session_hash,secret_hash,tool,scope,correlation_id)
          VALUES(:org,:id,:actor,:session,:secret,:tool,CAST(:scope AS jsonb),:correlation) RETURNING id,expires_at""",
                 **actor.bindings(), id=uuid4(), session=digest(session), secret=digest(token), tool=data.tool,
                 scope=data.scope.model_dump_json(), correlation=actor.correlation)
    return {**result, "token": token}


def revoke(db, actor, identifier):
    actor.require("ai.use")
    if run(db, """UPDATE ai_mcp_grants SET revoked_at=COALESCE(revoked_at,clock_timestamp())
                  WHERE org_id=:org AND actor_id=:actor AND id=:id""", **actor.bindings(), id=identifier).rowcount != 1:
        fail(404, "mcp_grant_not_found", "No se encontró la credencial temporal.")


def context(db, token):
    if not token or len(token) != 48:
        fail(403, "mcp_grant_invalid", "La credencial temporal no está disponible.")
    record = one(db, """SELECT g.org_id,g.actor_id,g.tool,g.scope,g.correlation_id
        FROM ai_mcp_grants g JOIN auth_sessions s ON s.token_hash=g.session_hash AND s.user_id=g.actor_id
        WHERE g.secret_hash=:secret AND g.expires_at>clock_timestamp() AND g.revoked_at IS NULL
              AND s.expires_at>clock_timestamp()""", secret=digest(token))
    if not record:
        fail(403, "mcp_grant_invalid", "La credencial temporal no está disponible.")
    actor = active_actor(db, record["org_id"], record["actor_id"], record["correlation_id"])
    actor.require("ai.use")
    actor.require(TOOLS[record["tool"]].permission)
    return actor, record


def main():
    from mcp import types
    from mcp.server import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError

    token = os.environ.pop("PROCURE_MCP_TOKEN", "")
    service = Enterprise(database_url())
    service.check()
    try:
        try:
            with service.sessions.begin() as db:
                _, registered = context(db, token)
        except HTTPException:
            raise SystemExit("La autorización temporal de MCP es inválida.") from None
        tool = registered["tool"]
        server = MCPServer("ProcureSphere AI · Lectura autorizada")

        def dispatch(scope: Scope) -> Retrieval:
            try:
                with service.sessions.begin() as db:
                    actor, record = context(db, token)
                    if record["tool"] != tool or packed(scope.model_dump(mode="json")) != packed(record["scope"]):
                        fail(403, "mcp_scope_forbidden", "La consulta excede el alcance autorizado.")
                    run(db, "SELECT set_config('statement_timeout', :timeout, true)",
                        timeout=f"{TOOLS[tool].timeout_ms}ms")
                    return invoke(db, actor, tool, scope)
            except HTTPException as exc:
                raise ToolError(exc.detail["code"]) from None
            except DBAPIError as exc:
                code = "tool_timeout" if getattr(exc.orig, "sqlstate", None) == "57014" else "tool_unavailable"
                raise ToolError(code) from None

        server.add_tool(dispatch, name=tool, description=TOOLS[tool].description, structured_output=True,
                        annotations=types.ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True,
                                                         openWorldHint=False))
        server.run(transport="stdio")
    finally:
        service.engine.dispose()


if __name__ == "__main__":
    main()
