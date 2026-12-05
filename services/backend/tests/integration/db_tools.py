"""Helpers to run the repository's database tooling (`infra/db`) from integration tests."""

import sys
from pathlib import Path

from alembic import command
from alembic.config import Config

INFRA_DB = Path(__file__).resolve().parents[4] / "infra" / "db"

# The tooling scripts are not a package: they sit next to alembic.ini.
if str(INFRA_DB) not in sys.path:
    sys.path.insert(0, str(INFRA_DB))


def _config(url: str) -> Config:
    config = Config(str(INFRA_DB / "alembic.ini"))
    config.attributes["sqlalchemy_url"] = url
    return config


def upgrade(url: str, revision: str = "head") -> None:
    command.upgrade(_config(url), revision)


def downgrade(url: str, revision: str = "base") -> None:
    command.downgrade(_config(url), revision)
