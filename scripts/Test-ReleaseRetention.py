"""Exercise reversible retention in a newly provisioned synthetic database only."""
import base64
import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from app.analytics.contracts import Filters
from app.analytics.router import capture
from app.enterprise.core import Actor, audit, one, rows, run
from app.enterprise.db import Enterprise
from app.enterprise.manage import maintenance, prepare, sample_id, url
from psycopg import sql

PROFILE = Path(os.environ.get("PROCURE_POSTGRES_HOME") or Path(os.environ["LOCALAPPDATA"]) / "ProcureSphereAI")
OLDER = 180
GROUP = "release.retention.synthetic"


def archive_eligible(db, actor, snapshot, held, *, path=None):
    actor.require("analytics.write")
    run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:scope,0))", scope=f"{GROUP}:{actor.org_id}:{snapshot}")
    matches = rows(db, """
        SELECT org_id,id,snapshot_id,created_by,created_at,request_key,request_digest,kind,format,digest,content
        FROM analytics_exports
        WHERE org_id=:org AND snapshot_id=:snapshot AND created_at < statement_timestamp()-make_interval(days=>:days)
        AND id<>:held ORDER BY id FOR UPDATE
    """, org=actor.org_id, snapshot=snapshot, held=held, days=OLDER)
    if path is None or not matches:
        return {"eligible": len(matches), "ids": [str(row["id"]) for row in matches], "executed": 0}
    entries = [{**{key: str(value) for key,value in row.items() if key!="content"},
                "content": base64.b64encode(row["content"]).decode("ascii")} for row in matches]
    raw = json.dumps(entries,sort_keys=True,separators=(",",":")).encode()
    with path.open("xb") as output:
        output.write(raw)
        output.flush()
        os.fsync(output.fileno())
    digest = hashlib.sha256(raw).hexdigest()
    assert path.read_bytes() == raw
    deleted = run(db, "DELETE FROM analytics_exports WHERE org_id=:org AND id=ANY(CAST(:ids AS uuid[]))",
                  org=actor.org_id, ids=[row["id"] for row in matches])
    assert deleted.rowcount==len(matches)
    audit(db, actor, GROUP+".archive", "analytics_snapshot", snapshot,
          metadata={"count": len(matches), "archive_sha256": digest})
    return {"eligible":len(matches),"executed":deleted.rowcount,"archive_sha256":digest}


def restore(db, actor, snapshot, path, sha256):
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == sha256
    recovered = 0
    for row in json.loads(raw):
        content = base64.b64decode(row.pop("content"),validate=True)
        assert row["org_id"] == str(actor.org_id) and row["snapshot_id"] == str(snapshot)
        assert hashlib.sha256(content).hexdigest() == row["digest"]
        row["content"] = content
        recovered += run(db, """INSERT INTO analytics_exports(org_id,id,snapshot_id,created_by,created_at,
                         request_key,request_digest,kind,format,content,digest)
                  VALUES(:org_id,:id,:snapshot_id,:created_by,:created_at,:request_key,:request_digest,:kind,:format,:content,:digest)
                  ON CONFLICT DO NOTHING""", **row).rowcount
    return recovered


def main():
    cfg = json.loads((PROFILE/"pg.json").read_text(encoding="utf-8-sig"))
    name = "procuresphere_test_"+uuid4().hex[:12]
    with maintenance(cfg) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        with tempfile.TemporaryDirectory(prefix="procure-release-retention-") as folder:
            root=Path(folder)
            prepare(cfg,name,root/"accounts.json")
            service=Enterprise(url(cfg,name,owner=True))
            org=sample_id("northstar")
            old,held,fresh=(uuid4() for _ in range(3))
            archive=root/"exports.json"
            try:
                with service.sessions.begin() as db:
                    person=one(db,"SELECT user_id,roles,department_id FROM memberships WHERE org_id=:org AND 'org_admin'=ANY(roles)",org=org)
                    actor=Actor(person["user_id"],org,tuple(person["roles"]),person["department_id"],uuid4())
                b=actor.bindings()
                seed=b'{"synthetic":true}'
                checksum=hashlib.sha256(seed).hexdigest()
                day=datetime.now(UTC).date()
                environment=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(enterprise=service)))
                snapshot=capture(Filters(start=day,end=day),environment,actor,str(uuid4())).id
                with service.sessions.begin() as db:
                    for identifier,age in ((old,181),(held,500),(fresh,2)):
                        run(db, """INSERT INTO analytics_exports(org_id,id,snapshot_id,created_by,created_at,request_key,request_digest,
                            kind,format,content,digest) VALUES(:org,:id,:snapshot,:actor,:date,:key,:digest,'quality','json',:content,:digest)""",
                            **b,snapshot=snapshot,id=identifier,date=datetime.now(UTC)-timedelta(days=age),
                            key=hashlib.sha256(identifier.bytes).hexdigest(),digest=checksum,content=seed)
                with service.sessions.begin() as db:
                    dry=archive_eligible(db,actor,snapshot,held)
                    assert dry=={"eligible":1,"ids":[str(old)],"executed":0}
                    assert one(db,"SELECT count(*) AS count FROM analytics_exports")["count"]==3
                    applied=archive_eligible(db,actor,snapshot,held,path=archive)
                with service.sessions.begin() as db:
                    ids={row["id"] for row in rows(db,"SELECT id FROM analytics_exports")}
                    assert ids=={held,fresh}
                    assert archive_eligible(db,actor,snapshot,held,path=archive)["eligible"]==0
                    assert one(db,"SELECT count(*) AS count FROM audit_events WHERE action=:action",action=GROUP+".archive")["count"]==1
                    restored=restore(db,actor,snapshot,archive,applied["archive_sha256"])
                    assert restored==1 and restore(db,actor,snapshot,archive,applied["archive_sha256"])==0
                    assert one(db,"SELECT digest FROM analytics_exports WHERE id=:id",id=old)["digest"]==checksum
                print(json.dumps({"dry_run":dry["eligible"],"archived":applied["executed"],"held":1,"recent":1,
                                  "repeat":0,"restored":restored,"audit":1,"sha256":applied["archive_sha256"]},separators=(",",":")))
            finally:
                service.engine.dispose()
    finally:
        with maintenance(cfg) as admin:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


if __name__ == "__main__":
    main()
