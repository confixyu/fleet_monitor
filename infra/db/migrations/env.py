"""Alembic environment: SQLAlchemy with the synchronous psycopg driver, explicit SQL only."""

import os
import sys
from pathlib import Path

from alembic import context
from sqlalchemy import create_engine

# `connection.py` sits next to alembic.ini and is not a package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from connection import admin_url  # noqa: E402

config = context.config


def _engine_url() -> str:
    """A URL set by the caller (tests) wins; otherwise it is built from the DB_* variables."""
    explicit = config.attributes.get("sqlalchemy_url")
    if explicit:
        return str(explicit)
    return admin_url(os.environ).render_as_string(hide_password=False)


def run_migrations_online() -> None:
    engine = create_engine(_engine_url())
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=None)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


run_migrations_online()
