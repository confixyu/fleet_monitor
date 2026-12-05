"""Enable LOGIN on the service roles and set their passwords from mounted secret files.

Runs after `alembic upgrade head` (the migrations create the roles NOLOGIN and without a
password). Required environment, see connection.py for the DB_* ones:
  PROCESSOR_RW_PASSWORD_FILE, VERIFY_RO_PASSWORD_FILE, FLEET_API_PASSWORD_FILE
  paths of the secret files
"""

import os
import sys
from collections.abc import Mapping
from pathlib import Path

import psycopg
from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parent))

from connection import admin_conninfo, read_secret  # noqa: E402

# Role -> environment variable holding the path of its password file.
ROLE_PASSWORD_FILES = {
    "processor_rw": "PROCESSOR_RW_PASSWORD_FILE",
    "verify_ro": "VERIFY_RO_PASSWORD_FILE",
    "fleet_api": "FLEET_API_PASSWORD_FILE",
}


def bootstrap_roles(conninfo: str, passwords: Mapping[str, str]) -> None:
    """Enable LOGIN and set the password of each role in `passwords`."""
    unknown = set(passwords) - set(ROLE_PASSWORD_FILES)
    if unknown:
        raise ValueError(f"not a service role: {sorted(unknown)}")
    with psycopg.connect(conninfo, autocommit=True) as connection:
        for role, password in passwords.items():
            # Identifiers and literals are composed by psycopg, never concatenated by hand.
            connection.execute(
                sql.SQL("ALTER ROLE {role} LOGIN PASSWORD {password}").format(
                    role=sql.Identifier(role), password=sql.Literal(password)
                )
            )


def main(environ: Mapping[str, str] | None = None) -> None:
    environ = os.environ if environ is None else environ
    passwords = {}
    for role, variable in ROLE_PASSWORD_FILES.items():
        path = environ.get(variable)
        if not path:
            raise SystemExit(f"missing environment variable {variable}")
        passwords[role] = read_secret(path)
    bootstrap_roles(admin_conninfo(environ), passwords)
    print("service roles ready:", ", ".join(sorted(passwords)))  # noqa: T201 - CLI output


if __name__ == "__main__":
    main()
