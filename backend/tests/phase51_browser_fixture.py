"""Explicitly isolated controls for browser evidence. Never started by the product."""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from time import sleep

import httpx2 as httpx
from sqlalchemy import text
from sqlalchemy.engine import make_url
from test_intelligence import TestAdapter, promoted

from app.enterprise.db import Enterprise, database_url, engine_for
from app.intelligence.contracts import ModelOutput
from app.intelligence.model import Ollama
from app.intelligence.store import record_probe
from app.intelligence.worker import work_once


def main():
    mode, *args = sys.argv[1:]
    url = make_url(database_url())
    if url.host != "127.0.0.1" or not (url.database or "").startswith("procuresphere_e2e_"):
        raise SystemExit("El navegador debe conectarse a una base sintética aislada.")
    service = Enterprise(url)
    owner = engine_for(database_url("PROCURE_EVAL_OWNER_URL"))
    try:
        if mode in {"probe", "offline"}:
            adapter = Ollama(True)
            if mode == "offline":
                class UnavailableHandler(BaseHTTPRequestHandler):
                    def do_GET(self):
                        self.send_response(503)
                        self.end_headers()

                class OfflineOllama(Ollama):
                    def _client(self):
                        return httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=3)

                with HTTPServer(("127.0.0.1", 0), UnavailableHandler) as local:
                    port = local.server_port
                    thread = Thread(target=local.serve_forever, daemon=True)
                    thread.start()
                    try:
                        status = OfflineOllama(True).probe()
                    finally:
                        local.shutdown()
                        thread.join(timeout=2)
                assert status["status"] == "MODEL_UNAVAILABLE", status
            else:
                status = adapter.probe()
            with service.sessions.begin() as db:
                record_probe(db, status)
        elif mode == "scope":
            with owner.connect() as db:
                organization = db.execute(text("SELECT id FROM organizations WHERE slug='northstar'")).scalar_one()
            promoted(owner, organization, args[0])
        elif mode == "policy-real":
            assert work_once(service, "phase51-browser-qwen", Ollama(True))
        elif mode == "reject":
            assert work_once(service, "phase51-browser-test", TestAdapter(ModelOutput(disposition="supported", references=[1])))
        elif mode == "recover-after":
            def pause(entry):
                file = Path(args[0])
                staging = file.with_suffix(".tmp")
                staging.write_text(json.dumps({"id": str(entry["id"]), "pid": os.getpid()}), encoding="utf-8")
                staging.replace(file)
                sleep(90)

            assert work_once(service, "phase51-browser-test-after", TestAdapter(), after_commit=pause)
        elif mode == "restart":
            assert not work_once(service, "phase51-browser-restarted", TestAdapter())
        elif mode == "abstain":
            assert work_once(service, "phase51-browser-preflight", TestAdapter())
        else:
            raise SystemExit("Modo de ensayo desconocido.")
    finally:
        service.engine.dispose()
        owner.dispose()


if __name__ == "__main__":
    main()
