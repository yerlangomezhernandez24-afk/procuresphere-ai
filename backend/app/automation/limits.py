from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

MAX_WORKFLOW_BYTES = 512 * 1024


class WorkflowBodyLimit:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if (scope["type"] != "http" or scope["method"] not in {"POST", "PUT"}
                or not scope["path"].startswith(("/api/v1/workflows", "/api/v1/automation", "/api/v1/ai/"))):
            await self.app(scope, receive, send)
            return
        content = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(content) + len(chunk) > MAX_WORKFLOW_BYTES:
                response = JSONResponse({"detail": {"code": "workflow_payload_too_large",
                    "message": "El cuerpo supera el tamaño permitido para workflows."}}, status_code=413,
                    headers={"Cache-Control": "no-store"})
                await response(scope, receive, send)
                return
            content.extend(chunk)
            if not message.get("more_body", False):
                break
        replay = {"type": "http.request", "body": bytes(content), "more_body": False}

        async def replay_body():
            if replay:
                message = dict(replay)
                replay.clear()
                return message
            return await receive()

        await self.app(scope, replay_body, send)
