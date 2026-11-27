"""Measure the full Analytics API using an isolated synthetic PostgreSQL population."""
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from time import perf_counter
from uuid import uuid4

from app.enterprise.db import engine_for
from app.main import app
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import make_url

ROOT = "/api/v1"
BASE = ROOT + "/analytics"
COUNT = 1000
RUNS = 5


def check(point, status):
    assert point.status_code == status, (point.status_code, point.text[:500])
    return point.json()


def run():
    owner_url = os.environ["PROCURE_EVAL_OWNER_URL"]
    owner = make_url(owner_url)
    service = make_url(os.environ["PROCURE_DATABASE_URL"])
    assert re.fullmatch(r"procuresphere_test_[a-f0-9]{12}", owner.database or "")
    assert owner.database == service.database and owner.host == service.host == "127.0.0.1"
    assert owner.port == service.port
    credentials = json.loads(Path(os.environ["PROCURE_TEST_DEMO"]).read_text(encoding="utf-8-sig"))["admin"]
    today = datetime.now(UTC).date().isoformat()
    engine = engine_for(owner_url)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        login = check(client.post(ROOT + "/auth/login", headers={"X-Procure-Login": "1"}, json=credentials), 200)
        organization = login["active_organization"]
        headers = {"X-Organization-ID": organization, "X-CSRF-Token": login["csrf_token"]}
        with engine.begin() as db:
            org = {"org": organization, "size": COUNT}
            assert db.execute(text("SELECT count(*) FROM requisitions")).scalar_one() == 0
            db.execute(text("""
                INSERT INTO requisitions(org_id,id,requester_id,department_id,cost_center_id,justification,
                                         priority,needed_on,currency,total,status,created_at)
                SELECT c.org_id,gen_random_uuid(),m.user_id,c.department_id,c.id,'Fixture sintético de volumen',
                       'NORMAL',current_date+1,'CRC',100,'APPROVED',date_trunc('day',now()) - interval '1 day'
                FROM (SELECT * FROM cost_centers WHERE org_id=:org ORDER BY id LIMIT 1) c
                JOIN (SELECT * FROM memberships WHERE org_id=:org ORDER BY user_id LIMIT 1) m ON m.org_id=c.org_id
                CROSS JOIN generate_series(1,:size)
            """), org)
            db.execute(text("""
                INSERT INTO audit_events(org_id,id,actor_id,action,resource,resource_id,correlation_id,new_state,occurred_at)
                SELECT r.org_id,gen_random_uuid(),r.requester_id,v.activity,'requisition',r.id,gen_random_uuid(),v.state,
                       r.created_at + v.elapsed * interval '1 minute'
                FROM requisitions r
                CROSS JOIN (VALUES ('requisition.created','DRAFT',0),('requisition.submit','SUBMITTED',1),
                           ('requisition.review','UNDER_REVIEW',17),('requisition.approve','APPROVED',45)) v(activity,state,elapsed)
                WHERE r.org_id=:org
            """), org)
            previous_day = db.execute(text("SELECT min(created_at)::date::text FROM requisitions WHERE org_id=:org"), org).scalar_one()
        captures = []
        graphs = []
        downloads = []
        reports = []
        summary = None
        for _ in range(RUNS):
            before = perf_counter()
            captured = check(client.post(BASE + "/snapshots", json={"start": previous_day, "end": today, "currency": "CRC"},
                          headers={**headers,"Idempotency-Key":str(uuid4())}), 201)
            captures.append(round((perf_counter() - before) * 1000, 1))
            assert captured["counts"]["requests"] == COUNT and captured["counts"]["events"] == COUNT*4
            before = perf_counter()
            graph = check(client.get(BASE + "/snapshots/" + captured["id"] + "/process?perspective=request", headers=headers), 200)["result"]
            graphs.append(round((perf_counter()-before)*1000,1))
            assert len(graph["edges"]) == 3 and graph["cases"] == COUNT and graph["variants"][0]["count"] == COUNT
            before = perf_counter()
            report = check(client.post(BASE + "/reports", json={"snapshot_id":captured["id"],"kind":"process","format":"json","perspective":"request"},
                                       headers={**headers,"Idempotency-Key":str(uuid4())}), 201)
            reports.append(round((perf_counter()-before)*1000,1))
            before = perf_counter()
            payload = client.get(BASE + "/exports/" + report["id"] + "/file", headers=headers)
            downloads.append(round((perf_counter()-before)*1000,1))
            assert payload.status_code == 200 and len(payload.content) == report["size"]
            summary = {"counts": captured["counts"], "report_bytes": report["size"]}
        with engine.connect() as db:
            stored = db.execute(text("SELECT round(avg(pg_column_size(payload)))::int FROM analytics_snapshots")).scalar_one()
        values = {"capture_ms":captures,"graph_ms":graphs,"report_ms":reports,"download_ms":downloads}
        return {**summary,"runs":RUNS,"stored_payload_bytes_avg":stored,
                **{key:{"samples":items,"median":median(items),"max":max(items)} for key,items in values.items()}}


if __name__ == "__main__":
    output = run()
    print("ANALYTICS_VOLUME " + json.dumps(output, separators=(",",":")))
