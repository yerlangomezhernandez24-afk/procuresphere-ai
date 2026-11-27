from pathlib import Path

from alembic import op

revision = "20261124_01"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    schema = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
    for statement in schema.split(";"):
        if statement.strip():
            op.execute(statement)


def downgrade():
    raise RuntimeError("Para recuperar datos usá un respaldo verificado con una base independiente.")

