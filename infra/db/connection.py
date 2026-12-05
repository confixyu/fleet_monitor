"""Connection settings of the database tooling (migrations, role bootstrap, seeds).

Tooling runs with the administrative role. Its password is read from a mounted secret file,
never from an environment variable or from code.
"""

from collections.abc import Mapping
from pathlib import Path

from psycopg.conninfo import make_conninfo
from sqlalchemy.engine import URL

DEFAULT_PORT = 5432


class ConnectionSettingsError(Exception):
    """A required DB_* variable is missing."""


def _required(environ: Mapping[str, str], name: str) -> str:
    value = environ.get(name)
    if not value:
        raise ConnectionSettingsError(f"missing environment variable {name}")
    return value


def read_secret(path: str) -> str:
    """Read a secret file; trailing newlines are not part of the secret."""
    return Path(path).read_text(encoding="utf-8").rstrip("\r\n")


def admin_conninfo(environ: Mapping[str, str]) -> str:
    """libpq connection string of the administrative role."""
    return make_conninfo(
        host=_required(environ, "DB_HOST"),
        port=int(environ.get("DB_PORT", DEFAULT_PORT)),
        dbname=_required(environ, "DB_NAME"),
        user=_required(environ, "DB_ADMIN_USER"),
        password=read_secret(_required(environ, "DB_ADMIN_PASSWORD_FILE")),
    )


def admin_url(environ: Mapping[str, str]) -> URL:
    """SQLAlchemy URL (psycopg driver) of the administrative role."""
    return URL.create(
        "postgresql+psycopg",
        username=_required(environ, "DB_ADMIN_USER"),
        password=read_secret(_required(environ, "DB_ADMIN_PASSWORD_FILE")),
        host=_required(environ, "DB_HOST"),
        port=int(environ.get("DB_PORT", DEFAULT_PORT)),
        database=_required(environ, "DB_NAME"),
    )
