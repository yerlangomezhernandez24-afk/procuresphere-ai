"""Rehearse lease and queue recovery by restarting a separate local PostgreSQL cluster."""
import json
import os
import secrets
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from app.enterprise.db import Enterprise
from app.enterprise.manage import prepare, sample_id, url
from app.integration.mapping import DEFAULT
from app.integration.worker import claim, complete
from app.sourcing.common import packed
from sqlalchemy import text

PORT = 55451


def run():
    token = uuid4().hex[:12]
    target = "procuresphere_test_" + token
    profile = Path(os.environ.get("PROCURE_POSTGRES_HOME") or Path(os.environ["LOCALAPPDATA"]) / "ProcureSphereAI")
    pg = profile / "pgsql" / "bin"
    with socket.socket() as port_check:
        port_check.bind(("127.0.0.1", PORT))
    field = {"port": PORT, "owner_password": secrets.token_urlsafe(32), "app_password": secrets.token_urlsafe(32)}
    with tempfile.TemporaryDirectory(prefix="procure-phase61-recovery-") as folder:
        root = Path(folder)
        data, pw, log = root/"data", root/"pg-pass.once", root/"pg.log"
        pw.write_text(field["owner_password"]+"\n", encoding="ascii")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        def control(binary, *args):
            return subprocess.run([str(pg/(binary+".exe")),*map(str,args)],check=True,
                                  stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags,timeout=40)
        control("initdb","-D",data,"-U","procure_owner","--auth=scram-sha-256","--pwfile",pw,"--encoding=UTF8","--no-locale")
        pw.unlink()
        def begin():
            control("pg_ctl","-w","-D",data,"-l",log,"-o",f"-p {PORT} -h 127.0.0.1 -c shared_buffers=32MB","start")
        def end():
            control("pg_ctl","-w","-D",data,"-m","fast","stop")
        running = False
        try:
            begin()
            running = True
            prepare(field,target,root/"accounts.json")
            owner = Enterprise(url(field,target,owner=True))
            worker = Enterprise(url(field,target,owner=False))
            try:
                org, actor, connector = sample_id("northstar"), sample_id("admin"), uuid4()
                args = {"org":org,"id":connector,"actor":actor,"k":"workflow.execution.completed"}
                with owner.sessions.begin() as db:
                    args["actor"] = db.execute(text("""SELECT user_id FROM memberships WHERE org_id=:org
                        AND 'org_admin'=ANY(roles) LIMIT 1"""),args).scalar_one()
                    db.execute(text("""INSERT INTO integration_connectors(org_id,id,created_by,name,state,subscribed,max_attempts)
                           VALUES(:org,:id,:actor,'Recovery','ACTIVE',ARRAY[:k],3)"""),args)
                    db.execute(text("""INSERT INTO integration_mappings(org_id,connector_id,version,fields,created_by)
                           VALUES(:org,:id,1,CAST(:fields AS jsonb),:actor)"""),{**args,"fields":packed(DEFAULT.model_dump()["fields"])})
                    db.execute(text("""INSERT INTO integration_events(org_id,id,event_type,resource_type,resource_id,
                         correlation_id,source,source_id,occurred_at,payload)
                        SELECT :org,gen_random_uuid(),:k,'automation_execution',gen_random_uuid(),gen_random_uuid(),
                             'automation_activity',i::text,clock_timestamp(),'{"state":"COMPLETED"}'
                        FROM generate_series(1,3) i"""),args)
                first = claim(worker)
                assert first and first["attempt"] == 1
                independent = claim(worker)
                assert independent and independent["id"] != first["id"]
                assert complete(worker,independent,"REMOTE_CONTRACT",422,None,25)
                def queue():
                    with owner.sessions.begin() as db:
                        return [tuple(x) for x in db.execute(text("""SELECT id,state,attempt,event_id,lease_token,prepared,result
                            FROM integration_outbox ORDER BY id"""))]
                before = queue()
                assert {row[1] for row in before} == {"PENDING","DEAD","LEASED"}
                end()
                running = False
                begin()
                running = True
                assert queue() == before
                time.sleep(8.1)
                stale = complete(worker,first,"REMOTE_CONTRACT",422,None,25)
                assert not stale
                recovered = claim(worker)
                assert recovered["id"] == first["id"] and recovered["attempt"] == 2
                assert recovered["lease_token"] != first["lease_token"] and recovered["body"] == first["body"]
                with owner.sessions.begin() as db:
                    recorded = db.execute(text("SELECT outcome FROM integration_attempts WHERE outbox_id=:id AND number=1"),
                                          {"id":first["id"]}).scalar_one()
                assert recorded == "LEASE_EXPIRED"
                print(json.dumps({"isolated_port":PORT,"revision":worker.check(),"preserved_states":["DEAD","LEASED","PENDING"],
                                  "recovered_attempt":2,"expired_fence":True,"same_body":True},separators=(",",":")))
            finally:
                owner.engine.dispose()
                worker.engine.dispose()
        finally:
            if running:
                end()


if __name__ == "__main__":
    run()
