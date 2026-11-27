import os
from pathlib import Path

from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from alembic import command

MIGRATION = "20261126_08"


def engine_for(url: str) -> Engine:
    if make_url(url).drivername != "postgresql+psycopg":
        raise ValueError("ProcureSphere requiere postgresql+psycopg")
    return create_engine(
        url, pool_pre_ping=True, pool_size=5, max_overflow=5,
        connect_args={"connect_timeout": 5, "options": "-c statement_timeout=15000 -c lock_timeout=8000"},
        hide_parameters=True,
    )


def database_url(variable: str = "PROCURE_DATABASE_URL") -> str:
    url = os.environ.get(variable)
    if not url:
        raise RuntimeError(f"Configurá {variable} antes de usar PostgreSQL.")
    return url


def migrate(engine: Engine) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parents[2] / "alembic"))
    with engine.begin() as connection:
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, "head")


def check_schema(session: Session) -> str:
    value = session.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    if value != MIGRATION:
        raise RuntimeError("La revisión de PostgreSQL no coincide con la aplicación.")
    return value


class Enterprise:
    def __init__(self, url: str, *, secure_cookie: bool = False) -> None:
        self.engine = engine_for(url)
        self.sessions = sessionmaker(self.engine)
        self.secure_cookie = secure_cookie

    def check(self) -> str:
        with self.sessions() as session:
            return check_schema(session)

