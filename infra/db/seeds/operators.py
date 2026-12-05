"""Idempotent seed: the demo operator, with an Argon2id hash (ADR-017, control B8).

Runs in `db-migrate` with `SEED_OPERATOR_EMAIL` and `SEED_OPERATOR_PASSWORD`. The password is
hashed here and never stored or printed. Running it again updates the hash, so changing the
password in `.env` and running `make up` rotates it.
"""

import os
import sys
import uuid
from collections.abc import Mapping
from pathlib import Path

import psycopg
from argon2 import PasswordHasher

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from connection import admin_conninfo  # noqa: E402

OPERATOR_NAMESPACE = uuid.UUID("5b0d7f4e-2a61-5c0e-8f3a-9d1e6b7c2a40")


class OperatorSeedError(Exception):
    """The operator cannot be seeded with the configuration given."""


def operator_id(email: str) -> uuid.UUID:
    return uuid.uuid5(OPERATOR_NAMESPACE, email)


def seed_operator(connection: psycopg.Connection, email: str, password: str) -> None:
    """Insert the operator, or refresh its password hash when the email already exists."""
    email = email.strip().lower()
    if not email:
        raise OperatorSeedError("SEED_OPERATOR_EMAIL is empty: set it in .env")
    if not password.strip():
        raise OperatorSeedError(
            "SEED_OPERATOR_PASSWORD is empty: set a long password in .env before `make up`"
        )
    password_hash = PasswordHasher().hash(password)  # Argon2id by default
    connection.execute(
        "INSERT INTO auth.operators (id, email, password_hash) VALUES (%s, %s, %s) "
        "ON CONFLICT (email) DO UPDATE SET password_hash = EXCLUDED.password_hash",
        (operator_id(email), email, password_hash),
    )
    connection.commit()


def main(environ: Mapping[str, str] | None = None) -> None:
    environ = os.environ if environ is None else environ
    email = environ.get("SEED_OPERATOR_EMAIL", "")
    password = environ.get("SEED_OPERATOR_PASSWORD", "")
    try:
        with psycopg.connect(admin_conninfo(environ)) as connection:
            seed_operator(connection, email, password)
    except OperatorSeedError as exc:
        raise SystemExit(f"operator seed failed: {exc}") from None
    print("seeded the operator")  # noqa: T201 - CLI output


if __name__ == "__main__":
    main()
