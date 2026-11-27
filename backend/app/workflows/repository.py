import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from .contracts import Graph, Workflow, WorkflowPage, WorkflowSummary, WorkflowUpdate, WorkflowWrite
from .example import EXAMPLE_ID, example_workflow
from .validation import validate_graph

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
CURRENT_SCHEMA = 1
HEAD = """
SELECT w.id, w.is_example, r.version, r.name, r.description, r.status,
       r.graph_json, r.saved_at AS updated_at
FROM workflows w
JOIN workflow_revisions r ON r.workflow_id = w.id AND r.version = w.head_version
"""


class StaleRevision(Exception):
    def __init__(self, current_version: int) -> None:
        self.current_version = current_version


class WorkflowRepository:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=5)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            with db:
                yield db
        finally:
            db.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > CURRENT_SCHEMA:
                raise RuntimeError("Unsupported database schema")
            for migration in sorted(MIGRATIONS.glob("*.sql")):
                revision = int(migration.name.split("_")[0])
                if version < revision <= CURRENT_SCHEMA:
                    if revision != version + 1:
                        raise RuntimeError("Missing database migration")
                    for statement in migration.read_text(encoding="utf-8").split(";"):
                        if statement.strip():
                            db.execute(statement)
                    db.execute(f"PRAGMA user_version = {revision}")
                    version = revision
            if version != CURRENT_SCHEMA:
                raise RuntimeError("Database schema did not reach the expected version")
            exists = db.execute("SELECT 1 FROM workflows WHERE id = ?", (str(EXAMPLE_ID),))
            if exists.fetchone() is None:
                self._insert(db, EXAMPLE_ID, example_workflow(), is_example=True)

    def schema_version(self) -> int:
        with self.connect() as db:
            return db.execute("PRAGMA user_version").fetchone()[0]

    def list(self, limit: int, offset: int) -> WorkflowPage:
        with self.connect() as db:
            rows = db.execute(
                HEAD + " ORDER BY r.saved_at DESC, w.id ASC LIMIT ? OFFSET ?",
                (limit + 1, offset),
            ).fetchall()
        return WorkflowPage(
            items=[self._summary(row) for row in rows[:limit]],
            next_offset=offset + limit if len(rows) > limit else None,
        )

    def get(self, workflow_id: UUID) -> Workflow | None:
        with self.connect() as db:
            row = db.execute(HEAD + " WHERE w.id = ?", (str(workflow_id),)).fetchone()
        return self._workflow(row) if row else None

    def create(self, data: WorkflowWrite) -> Workflow:
        with self.connect() as db:
            return self._insert(db, uuid4(), data, is_example=False)

    def update(self, workflow_id: UUID, data: WorkflowUpdate) -> Workflow | None:
        with self.connect() as db:
            version = data.version + 1
            updated = db.execute(
                "UPDATE workflows SET head_version = ? WHERE id = ? AND head_version = ?",
                (version, str(workflow_id), data.version),
            )
            if updated.rowcount != 1:
                head = db.execute(
                    "SELECT head_version FROM workflows WHERE id = ?", (str(workflow_id),)
                ).fetchone()
                if head is None:
                    return None
                raise StaleRevision(head["head_version"])
            self._save_revision(db, workflow_id, version, data)
            return self._workflow(db.execute(HEAD + " WHERE w.id = ?", (str(workflow_id),)).fetchone())

    def _insert(
        self, db: sqlite3.Connection, workflow_id: UUID, data: WorkflowWrite, *, is_example: bool
    ) -> Workflow:
        db.execute("INSERT INTO workflows VALUES (?, 1, ?)", (str(workflow_id), is_example))
        self._save_revision(db, workflow_id, 1, data)
        return self._workflow(db.execute(HEAD + " WHERE w.id = ?", (str(workflow_id),)).fetchone())

    @staticmethod
    def _save_revision(
        db: sqlite3.Connection, workflow_id: UUID, version: int, data: WorkflowWrite
    ) -> None:
        db.execute(
            """INSERT INTO workflow_revisions
               (workflow_id, version, name, description, status, graph_json, saved_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (str(workflow_id), version, data.name, data.description, data.status,
             data.graph.model_dump_json(), datetime.now(UTC).isoformat(timespec="microseconds")),
        )

    @staticmethod
    def _summary(row: sqlite3.Row) -> WorkflowSummary:
        return WorkflowSummary.model_validate({k: row[k] for k in row.keys() if k != "graph_json"})

    def _workflow(self, row: sqlite3.Row) -> Workflow:
        graph = Graph.model_validate_json(row["graph_json"])
        return Workflow(**self._summary(row).model_dump(), graph=graph, validation=validate_graph(graph))

