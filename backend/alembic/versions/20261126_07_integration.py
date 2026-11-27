from pathlib import Path

from alembic import op

revision = "20261126_07"
down_revision = "20261126_06"
branch_labels = None
depends_on = None


def upgrade():
    for statement in Path(__file__).with_suffix(".sql").read_text(encoding="utf-8").split("\n-- statement\n"):
        if statement.strip():
            op.execute(statement)


def downgrade():
    raise RuntimeError("Restaurá el respaldo anterior sobre una base independiente.")
