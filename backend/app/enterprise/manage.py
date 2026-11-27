import argparse
import hashlib
import json
import os
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

import psycopg
from psycopg import sql
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from ..sourcing.seed import DEMO_SUPPLIERS, seed_suppliers
from ..workflows.contracts import Graph, WorkflowWrite
from ..workflows.example import EXAMPLE_ID, example_workflow
from .auth import HASHER
from .core import one, run
from .db import engine_for, migrate
from .workflow_store import insert_revision, insert_workflow

LOCAL_DB = "procuresphere"
TEST_NAME = re.compile(r"procuresphere_(?:test|e2e)_[a-f0-9]{12}\Z")
ORG_KEY = ["northstar", "pacific"]
ORGS = {
    "northstar": ("Northstar Technologies", "Information Technology", "IT-INFRA-001", "10000.00"),
    "pacific": ("Pacific Operations Group", "Operations", "OPS-001", "3500.00"),
}
ACCOUNTS = {
    "requester": ("Alex Chen", [("northstar", ["requester"])]),
    "approver": ("Jordan Vega", [("northstar", ["approver"])]),
    "reviewer": ("Sam Patel", [("northstar", ["approver"])]),
    "budget": ("Morgan Reed", [("northstar", ["budget_manager"])]),
    "payables": ("Avery Brooks", [("northstar", ["payables_analyst"])]),
    "finance": ("Dana Flores", [("northstar", ["financial_approver"])]),
    "receiving": ("Irene Ng", [("northstar", ["receiving_officer"])]),
    "auditor": ("Taylor Ortiz", [("northstar", ["auditor"])]),
    "admin": ("Casey Silva", [("northstar", ["org_admin"]), ("pacific", ["org_admin"])]),
    "procurement": ("Riley Mora", [("northstar", ["procurement_officer"])]),
    "pacific": ("Avery Solís", [("pacific", ["requester", "budget_manager"])]),
    "pacific_approver": ("Jamie Lin", [("pacific", ["approver"])]),
    "disabled": ("Disabled Account", [("northstar", ["requester"])]),
}


def sample_id(key: str) -> UUID:
    return uuid5(NAMESPACE_URL, "procuresphere.local/" + key)


def config(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if type(data.get("port")) is not int or not 1024 <= data["port"] <= 65535:
        raise ValueError("Configuración de puerto PostgreSQL inválida.")
    return data


def url(data: dict, db: str, *, owner: bool) -> str:
    name = "procure_owner" if owner else "procure_app"
    return URL.create("postgresql+psycopg", username=name,
                      password=data["owner_password"] if owner else data["app_password"],
                      host="127.0.0.1", port=data["port"], database=db).render_as_string(hide_password=False)


def maintenance(data: dict):
    return psycopg.connect(host="127.0.0.1", port=data["port"], user="procure_owner",
                           password=data["owner_password"], dbname="postgres", autocommit=True)


def backup_legacy(source: Path, backups: Path) -> tuple[Path, str]:
    backups.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S") + "-" + secrets.token_hex(4)
    snapshot = backups / ("phase0-" + stamp + ".sqlite3")
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        with closing(sqlite3.connect(snapshot)) as output:
            db.backup(output)
    with closing(sqlite3.connect(snapshot)) as verify:
        if verify.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise RuntimeError("El respaldo SQLite no pasó la verificación de integridad.")
        if verify.execute("PRAGMA foreign_key_check").fetchall():
            raise RuntimeError("El respaldo SQLite contiene referencias inconsistentes.")
    with snapshot.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    snapshot.with_suffix(".sha256").write_text(digest + "  " + snapshot.name + "\n", encoding="utf-8")
    return snapshot, digest


def import_legacy(db: Session, org: UUID, snapshot: Path, digest: str):
    if one(db, "SELECT digest FROM legacy_imports WHERE org_id=:org AND digest=:hash", org=org, hash=digest):
        return
    with closing(sqlite3.connect(snapshot.resolve().as_uri() + "?mode=ro", uri=True)) as legacy:
        legacy.row_factory = sqlite3.Row
        workflows = legacy.execute("SELECT id,head_version,is_example FROM workflows").fetchall()
        revisions = legacy.execute("SELECT * FROM workflow_revisions ORDER BY workflow_id,version").fetchall()
    for record in workflows:
        run(db, """
            INSERT INTO workflows(org_id,id,head_version,is_example) VALUES (:org,:id,:version,:example)
        """, org=org, id=UUID(record["id"]), version=record["head_version"], example=bool(record["is_example"]))
    for rev in revisions:
        graph = Graph.model_validate_json(rev["graph_json"])
        write = WorkflowWrite(name=rev["name"], description=rev["description"], status=rev["status"], graph=graph)
        insert_revision(db, org, UUID(rev["workflow_id"]), rev["version"], write,
                        datetime.fromisoformat(rev["saved_at"]))
    run(db, """
        INSERT INTO legacy_imports(org_id,digest,workflow_count,revision_count) VALUES (:org,:hash,:w,:r)
    """, org=org, hash=digest, w=len(workflows), r=len(revisions))
    return len(workflows), len(revisions)


def seed(db: Session, demo: dict, legacy: tuple[Path, str] | None = None):
    today = datetime.now(UTC).date()
    for slug, (company, department, center, amount) in ORGS.items():
        org, dept, center_id = (sample_id(slug + suffix) for suffix in ("", "/dept", "/center"))
        run(db, "INSERT INTO organizations VALUES (:org,:slug,:name) ON CONFLICT DO NOTHING",
            org=org, slug=slug, name=company)
        run(db, "INSERT INTO departments VALUES (:org,:id,:name) ON CONFLICT DO NOTHING",
            org=org, id=dept, name=department)
        run(db, "INSERT INTO cost_centers VALUES (:org,:id,:dept,:code,:name) ON CONFLICT DO NOTHING",
            org=org, id=center_id, dept=dept, code=center, name=department)
        run(db, """
            INSERT INTO budgets(org_id,id,cost_center_id,currency,starts_on,ends_on,allocated)
            VALUES (:org,:id,:center,'USD',:start,:end,:amount) ON CONFLICT DO NOTHING
        """, org=org, id=sample_id(slug + "/budget"), center=center_id, amount=Decimal(amount),
            start=today.replace(month=1, day=1), end=today.replace(month=12, day=31))
    for label, (name, memberships) in ACCOUNTS.items():
        account = demo[label]
        user_id = sample_id("account/" + label)
        if not one(db, "SELECT id FROM users WHERE id=:id", id=user_id):
            run(db, """
                INSERT INTO users(id,email,name,password_hash,active) VALUES (:id,:email,:name,:hash,:active)
            """, id=user_id, email=account["email"], name=name, hash=HASHER.hash(account["password"]),
                active=label != "disabled")
        for slug, roles in memberships:
            run(db, """
                INSERT INTO memberships(org_id,user_id,roles,department_id)
                VALUES (:org,:user,:roles,:dept) ON CONFLICT DO NOTHING
            """, org=sample_id(slug), user=user_id, roles=roles,
                dept=sample_id(slug + "/dept") if "requester" in roles else None)
    seed_suppliers(db, demo, sample_id)
    counts = import_legacy(db, sample_id("northstar"), *legacy) if legacy else None
    for slug in ORG_KEY:
        org = sample_id(slug)
        if not one(db, "SELECT id FROM workflows WHERE org_id=:org AND id=:id", org=org, id=EXAMPLE_ID):
            insert_workflow(db, org, EXAMPLE_ID, example_workflow(), example=True)
    return counts


def grant_runtime(db: Session):
    run(db, "REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    run(db, "GRANT USAGE ON SCHEMA public TO procure_app")
    run(db, """
        GRANT SELECT ON alembic_version,organizations,users,memberships,departments,cost_centers,
            budgets,requisitions,requisition_lines,approval_decisions,budget_reservations,
            audit_events,idempotency_records,auth_sessions,login_attempts,workflows,workflow_revisions
        TO procure_app
    """)
    run(db, """
        GRANT INSERT ON users,memberships,budgets,requisitions,requisition_lines,approval_decisions,
            budget_reservations,audit_events,idempotency_records,auth_sessions,login_attempts,
            workflows,workflow_revisions TO procure_app
    """)
    run(db, "GRANT UPDATE ON memberships,budgets,requisitions,login_attempts,workflows TO procure_app")
    run(db, """
        GRANT SELECT,INSERT ON suppliers,supplier_revisions,supplier_memberships,rfqs,rfq_invitations,
            quote_revisions,sourcing_awards,purchase_orders,purchase_order_lines,goods_receipts,
            goods_receipt_lines,budget_commitments,budget_movements,procurement_idempotency TO procure_app
    """)
    run(db, """
        GRANT UPDATE ON suppliers,supplier_memberships,rfqs,quote_revisions,sourcing_awards,purchase_orders,
            purchase_order_lines,budget_commitments TO procure_app
    """)
    run(db, "GRANT DELETE ON auth_sessions,requisition_lines,rfq_invitations TO procure_app")
    run(db, """
        GRANT SELECT, INSERT ON ap_documents,ap_extractions,ap_invoices,ap_invoice_revisions,
          ap_invoice_lines,ap_policies,ap_match_runs,ap_receipt_allocations,ap_exceptions,ap_financial_decisions TO procure_app
    """)
    run(db, "GRANT UPDATE ON ap_invoices,ap_exceptions TO procure_app")
    run(db, "GRANT UPDATE (status,version) ON ap_documents TO procure_app")
    run(db, "GRANT UPDATE (released_at) ON ap_receipt_allocations TO procure_app")
    run(db, "GRANT UPDATE (ap_allocated) ON goods_receipt_lines TO procure_app")
    run(db, """GRANT SELECT, INSERT ON automation_versions,automation_outbox,automation_executions,
        automation_steps,automation_attempts,automation_tasks,automation_activity,automation_incidents,automation_workers
        TO procure_app""")
    run(db, """GRANT UPDATE (state,event_type,published_by,published_at,ended_at)
        ON automation_versions TO procure_app""")
    run(db, """GRANT UPDATE (handled_at,available_at,attempts,disposition) ON automation_outbox TO procure_app""")
    run(db, """GRANT UPDATE ON automation_executions,automation_steps,automation_attempts,automation_tasks,
        automation_incidents,automation_workers TO procure_app""")
    run(db, "GRANT DELETE ON automation_workers TO procure_app")
    run(db, """GRANT SELECT, INSERT ON ai_knowledge,ai_passages,ai_document_reviews,ai_runs,ai_run_events,
           ai_proposals,ai_runtime_probes,ai_mcp_grants TO procure_app""")
    run(db, "GRANT SELECT ON ai_evaluations TO procure_app")
    run(db, "GRANT UPDATE ON ai_runs,ai_runtime_probes TO procure_app")
    run(db, """GRANT UPDATE (state,version,reviewer,reason,request_key,decided_at) ON ai_proposals TO procure_app""")
    run(db, "GRANT UPDATE (revoked_at) ON ai_mcp_grants TO procure_app")
    run(db, "GRANT DELETE ON ai_mcp_grants,ai_runs TO procure_app")
    run(db, "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO procure_app")


def credentials(path: Path) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    demo = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    missing = (ACCOUNTS.keys() | DEMO_SUPPLIERS.keys()) - demo.keys()
    if missing:
        for label in sorted(missing):
            demo[label] = {"email": label + "@procuresphere.test", "password": secrets.token_urlsafe(24)}
        temporary = path.with_name(path.name + "." + secrets.token_hex(8) + ".tmp")
        with temporary.open("x", encoding="utf-8") as output:
            json.dump(demo, output, indent=2)
        temporary.replace(path)
    return demo


def prepare(data: dict, name: str, demo_path: Path, legacy_file: Path | None = None, backups: Path | None = None):
    with maintenance(data) as db:
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname='procure_app'").fetchone():
            db.execute(sql.SQL("CREATE ROLE procure_app LOGIN PASSWORD {}").format(sql.Literal(data["app_password"])))
        if not db.execute("SELECT 1 FROM pg_database WHERE datname=%s", (name,)).fetchone():
            db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        db.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name)))
        db.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO procure_app").format(sql.Identifier(name)))
    engine = engine_for(url(data, name, owner=True))
    try:
        migrate(engine)
        demo = credentials(demo_path)
        with Session(engine) as db, db.begin():
            run(db, "SELECT pg_advisory_xact_lock(2026112401)")
            legacy = None
            imported = one(db, "SELECT digest FROM legacy_imports WHERE org_id=:org LIMIT 1", org=sample_id("northstar"))
            if legacy_file and legacy_file.is_file() and not imported:
                legacy = backup_legacy(legacy_file, backups)
            counts = seed(db, demo, legacy)
            grant_runtime(db)
        if counts:
            print(f"Respaldo SQLite verificado, SHA-256 {legacy[1]}. {counts[0]} workflows y {counts[1]} revisiones.")
    finally:
        engine.dispose()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["prepare", "url", "owner-url", "drop-test", "migrate"])
    parser.add_argument("--config", type=Path)
    parser.add_argument("--database", default=LOCAL_DB)
    parser.add_argument("--demo", type=Path)
    parser.add_argument("--legacy", type=Path)
    parser.add_argument("--backups", type=Path)
    args = parser.parse_args()
    if args.action == "migrate":
        engine = engine_for(os.environ["PROCURE_MIGRATION_DATABASE_URL"])
        try:
            migrate(engine)
        finally:
            engine.dispose()
        return
    cfg = config(args.config)
    if args.database != LOCAL_DB and not TEST_NAME.fullmatch(args.database):
        parser.error("La base debe corresponder al entorno dedicado de ProcureSphere.")
    if args.action == "drop-test":
        if not TEST_NAME.fullmatch(args.database):
            parser.error("Solo se puede limpiar una base temporal de pruebas.")
        with maintenance(cfg) as db:
            db.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(args.database)))
    elif args.action in {"url", "owner-url"}:
        print(url(cfg, args.database, owner=args.action == "owner-url"))
    else:
        if args.demo is None or (args.legacy and not args.backups):
            parser.error("Indicá el archivo de credenciales y la carpeta para respaldos si corresponde.")
        prepare(cfg, args.database, args.demo, args.legacy, args.backups)
        print("Esquema y datos sintéticos disponibles.")


if __name__ == "__main__":
    main()

