"""Issue device tokens (ADR-017). Runs on the host, never inside a service image.

This is the only place that holds the device signing key. It lives outside `src/` so the
Dockerfile, which copies only `src/`, cannot ship it.

Usage (from the repository root, through the Makefile):
  make device-token DEVICE=<device_id> VEHICLE=<vehicle_id>   prints one token
  make load-tokens                                            writes secrets/k6-device-tokens.json
                                                              (tokens valid for 1 day)

Before signing, the device is looked up with the read-only role `verify_ro`: it must exist,
not be revoked, and belong to the given vehicle. Settings (all optional):
  DB_HOST (127.0.0.1), DB_PORT (5432), DB_NAME (fleet)
  VERIFY_RO_PASSWORD_FILE   (secrets/verify_ro_password)
  DEVICE_SIGNING_KEY_FILE   (secrets/device_signing_private.pem)
  JWT_ISSUER (fleet-monitor), DEVICE_TOKEN_TTL_DAYS (30, at most 90; single-device tokens only)
"""

import argparse
import json
import os
import sys
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol

import jwt
import psycopg
from psycopg.conninfo import make_conninfo

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
SECRETS_DIR = REPOSITORY_ROOT / "secrets"
DEFAULT_TOKENS_FILE = SECRETS_DIR / "k6-device-tokens.json"
DEVICE_AUDIENCE = "fleet-ingestion"
DEFAULT_ISSUER = "fleet-monitor"
DEFAULT_TTL_DAYS = 30
MAX_TTL_DAYS = 90
# Simulator tokens are throwaway: a leaked file is worthless after a day.
LOAD_TOKEN_TTL_DAYS = 1
DEFAULT_DB_HOST = "127.0.0.1"
DEFAULT_DB_PORT = 5432
DEFAULT_DB_NAME = "fleet"
DB_CONNECT_TIMEOUT_S = 5
DB_ROLE = "verify_ro"
# The secrets directory is 0700 and gates access; the file itself must be readable by the
# unprivileged user of the k6 container.
TOKENS_FILE_MODE = 0o644


class ProvisioningError(Exception):
    """No token can be issued; the message says why and is safe to print."""


class DeviceCatalog(Protocol):
    """Read-only view of the registered devices."""

    def vehicle_of(self, device_id: uuid.UUID) -> uuid.UUID | None:
        """Vehicle of an active (not revoked) device, or None if there is none."""
        ...

    def active_devices(self) -> Sequence[tuple[uuid.UUID, uuid.UUID]]:
        """`(device_id, vehicle_id)` of every active device."""
        ...


class PostgresDeviceCatalog:
    """Reads `fleet.devices` with the `verify_ro` role."""

    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo

    def vehicle_of(self, device_id: uuid.UUID) -> uuid.UUID | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT vehicle_id FROM fleet.devices WHERE id = %s AND revoked_at IS NULL",
                (device_id,),
            ).fetchone()
        return None if row is None else row[0]

    def active_devices(self) -> list[tuple[uuid.UUID, uuid.UUID]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, vehicle_id FROM fleet.devices WHERE revoked_at IS NULL ORDER BY id"
            ).fetchall()
        return [(row[0], row[1]) for row in rows]

    def _connect(self) -> psycopg.Connection:
        try:
            return psycopg.connect(self._conninfo)
        except psycopg.OperationalError:
            # The driver message can name the host and user; keep the output short and clear.
            raise ProvisioningError(
                "cannot connect to the database: is it up (`make up`) and was it seeded?"
            ) from None


class Provisioner:
    """Signs device tokens after checking the device against the catalog."""

    def __init__(
        self,
        catalog: DeviceCatalog,
        private_key_pem: bytes,
        issuer: str,
        ttl: timedelta,
    ) -> None:
        self._catalog = catalog
        self._private_key_pem = private_key_pem
        self._issuer = issuer
        self._ttl = ttl

    def issue(
        self, device_id: uuid.UUID, vehicle_id: uuid.UUID, now: datetime | None = None
    ) -> str:
        owner = self._catalog.vehicle_of(device_id)
        if owner is None:
            raise ProvisioningError(f"device {device_id} is not registered or is revoked")
        if owner != vehicle_id:
            raise ProvisioningError(f"device {device_id} does not belong to vehicle {vehicle_id}")
        return self._sign(device_id, vehicle_id, now or datetime.now(UTC))

    def issue_all(self, now: datetime | None = None) -> list[dict[str, str]]:
        """One token per active device, signed for the vehicle the catalog says it belongs to."""
        issued_at = now or datetime.now(UTC)
        return [
            {
                "device_id": str(device_id),
                "vehicle_id": str(vehicle_id),
                "token": self._sign(device_id, vehicle_id, issued_at),
            }
            for device_id, vehicle_id in self._catalog.active_devices()
        ]

    def _sign(self, device_id: uuid.UUID, vehicle_id: uuid.UUID, now: datetime) -> str:
        claims = {
            "sub": str(device_id),
            "vid": str(vehicle_id),
            "aud": DEVICE_AUDIENCE,
            "iss": self._issuer,
            "iat": int(now.timestamp()),
            "exp": int((now + self._ttl).timestamp()),
        }
        return jwt.encode(claims, self._private_key_pem, algorithm="EdDSA")


def write_bulk(provisioner: Provisioner, target: Path) -> int:
    """Write the tokens of every active device to `target`; return how many were written."""
    entries = provisioner.issue_all()
    target.parent.mkdir(parents=True, exist_ok=True)
    # Created with the final mode, so the tokens are never readable more widely than intended.
    temporary = target.with_name(target.name + ".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, TOKENS_FILE_MODE)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(entries, handle)
    temporary.chmod(TOKENS_FILE_MODE)
    temporary.replace(target)
    return len(entries)


def _read_secret(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").rstrip("\r\n")
    except OSError:
        raise ProvisioningError(f"cannot read {path}: run `make keys` / `make up` first") from None


def ensure_inside_secrets(path: Path, secrets_dir: Path = SECRETS_DIR) -> Path:
    """Return the resolved `path`; refuse whatever lands outside `secrets/` (`..`, symlinks)."""
    resolved = path.resolve()
    if not resolved.is_relative_to(secrets_dir.resolve()):
        raise ProvisioningError("the output must be inside the secrets/ directory")
    return resolved


def resolve_ttl(mode: str, environ: Mapping[str, str], requested_days: int | None) -> timedelta:
    """Token lifetime: 1 day for the simulator, `DEVICE_TOKEN_TTL_DAYS` for a single device.

    Never more than `MAX_TTL_DAYS`, whatever the source.
    """
    if requested_days is not None:
        days = requested_days
    elif mode == "bulk":
        days = LOAD_TOKEN_TTL_DAYS
    else:
        raw = environ.get("DEVICE_TOKEN_TTL_DAYS", str(DEFAULT_TTL_DAYS))
        try:
            days = int(raw)
        except ValueError:
            raise ProvisioningError("DEVICE_TOKEN_TTL_DAYS must be a whole number") from None
    if not 1 <= days <= MAX_TTL_DAYS:
        raise ProvisioningError(f"DEVICE_TOKEN_TTL_DAYS must be between 1 and {MAX_TTL_DAYS}")
    return timedelta(days=days)


def build_provisioner(environ: Mapping[str, str], ttl: timedelta) -> Provisioner:
    key_path = Path(
        environ.get("DEVICE_SIGNING_KEY_FILE", SECRETS_DIR / "device_signing_private.pem")
    )
    password_path = Path(environ.get("VERIFY_RO_PASSWORD_FILE", SECRETS_DIR / "verify_ro_password"))
    conninfo = make_conninfo(
        host=environ.get("DB_HOST", DEFAULT_DB_HOST),
        port=int(environ.get("DB_PORT", DEFAULT_DB_PORT)),
        dbname=environ.get("DB_NAME", DEFAULT_DB_NAME),
        user=DB_ROLE,
        password=_read_secret(password_path),
        connect_timeout=DB_CONNECT_TIMEOUT_S,
    )
    return Provisioner(
        catalog=PostgresDeviceCatalog(conninfo),
        private_key_pem=_read_secret(key_path).encode(),
        issuer=environ.get("JWT_ISSUER", DEFAULT_ISSUER),
        ttl=ttl,
    )


def _parse_uuid(value: str, name: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise ProvisioningError(f"{name} is not a valid UUID") from None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Issue device tokens.")
    modes = parser.add_subparsers(dest="mode", required=True)
    one = modes.add_parser("device", help="print the token of one device")
    one.add_argument("--device", required=True)
    one.add_argument("--vehicle", required=True)
    bulk = modes.add_parser("bulk", help="write the tokens of every seeded device")
    bulk.add_argument("--output", type=Path, default=DEFAULT_TOKENS_FILE)
    bulk.add_argument("--ttl-days", type=int, default=None, help="default: 1 day")
    return parser


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    args = _parser().parse_args(argv)
    env = os.environ if environ is None else environ
    try:
        ttl = resolve_ttl(args.mode, env, getattr(args, "ttl_days", None))
        output = ensure_inside_secrets(args.output) if args.mode == "bulk" else None
        provisioner = build_provisioner(env, ttl)
        if output is None:
            device = _parse_uuid(args.device, "DEVICE")
            vehicle = _parse_uuid(args.vehicle, "VEHICLE")
            print(provisioner.issue(device, vehicle))  # noqa: T201 - the token is the output
        else:
            count = write_bulk(provisioner, output)
            print(f"wrote {count} device tokens to {output}")  # noqa: T201 - CLI output
    except ProvisioningError as error:
        print(f"error: {error}", file=sys.stderr)  # noqa: T201 - CLI output
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
