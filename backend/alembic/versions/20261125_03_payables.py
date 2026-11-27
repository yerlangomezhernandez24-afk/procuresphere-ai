from pathlib import Path

from alembic import op

revision = "20261125_03"
down_revision = "20261124_02"
branch_labels = None
depends_on = None


def upgrade():
    source = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
    for statement in source.split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade():
    raise RuntimeError("Restaurá el respaldo de Fase 2 en una base independiente.")
