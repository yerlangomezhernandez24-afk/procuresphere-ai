"""Hold a real order row lock until Playwright closes its isolated fixture pipe."""
import os
import sys
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.enterprise.db import engine_for

if __name__ == "__main__":
    database = os.environ["PROCURE_E2E_DATABASE_URL"]
    instance = make_url(database)
    if instance.host != "127.0.0.1" or not (instance.database or "").startswith("procuresphere_e2e_"):
        raise SystemExit("El fixture solo opera en la base local desechable de Playwright.")
    engine = engine_for(database)
    try:
        with engine.begin() as connection:
            result = connection.execute(
                text("SELECT id FROM purchase_orders WHERE id=:order FOR UPDATE"),
                {"order": UUID(sys.argv[1])},
            ).scalar_one()
            print(f"LOCKED {result}", flush=True)
            sys.stdin.readline()
    finally:
        engine.dispose()
