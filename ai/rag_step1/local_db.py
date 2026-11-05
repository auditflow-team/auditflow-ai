"""Explicit local experiment bootstrap using unchanged existing migrations/seed CLI."""

import os
from pathlib import Path
import subprocess
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


def require_isolated_url(url: str, experiment: str):
    if experiment not in ("structure", "fixed"):
        raise ValueError("Unknown experiment")
    parsed = make_url(url)
    if parsed.database not in (f"auditflow_rag_{experiment}", f"auditflow_rag_test_{experiment}"):
        raise ValueError("Refusing a non-isolated/mismatched experiment database")
    if parsed.drivername != "postgresql+psycopg":
        raise ValueError("Use postgresql+psycopg")
    return parsed


def prepare(url: str, experiment: str, metadata: Path, pdf_dir: Path):
    parsed = require_isolated_url(url, experiment)
    # Explicit bootstrap only; the indexing/store path never creates DBs or tables.
    admin = create_engine(parsed.set(database="postgres"), isolation_level="AUTOCOMMIT", hide_parameters=True)
    try:
        with admin.connect() as conn:
            exists = conn.execute(text("SELECT 1 FROM pg_database WHERE datname=:name"),
                                  {"name": parsed.database}).scalar()
            if not exists:
                conn.exec_driver_sql(f'CREATE DATABASE "{parsed.database}"')
    finally:
        admin.dispose()
    engine = create_engine(parsed, hide_parameters=True)
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        backend = Path(__file__).resolve().parents[2] / "backend"
        env = dict(os.environ, DATABASE_URL=url, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        # Programmatic Alembic config avoids reading the Korean INI as Windows cp949.
        # env.py still supplies DATABASE_URL and executes the exact existing revisions.
        migration = ("from alembic.config import Config; from alembic import command; "
                     "c=Config(); c.set_main_option('script_location','alembic'); command.upgrade(c,'head')")
        subprocess.run([sys.executable, "-c", migration],
                       cwd=backend, env=env, check=True)
        subprocess.run([sys.executable, "-m", "scripts.seed_documents", "--metadata", str(metadata.resolve()),
                        "--files", str(pdf_dir.resolve())], cwd=backend, env=env, check=True)
    finally:
        engine.dispose()
