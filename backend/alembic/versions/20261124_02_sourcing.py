from pathlib import Path

from alembic import op

revision = "20261124_02"
down_revision = "20261124_01"
branch_labels = None
depends_on = None


def upgrade():
    script = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
    for statement in script.split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade():
    raise RuntimeError("Usá una restauración de Phase 1 en una base separada.")
