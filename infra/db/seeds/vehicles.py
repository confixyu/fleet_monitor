"""Idempotent seed: synthetic vehicles, each with one device (data-model.md section 6).

Ids are `uuid5` over a fixed namespace, so every run (and every environment) produces the
same ids and the simulator and the provisioning script can derive them without a lookup.
"""

import os
import sys
import uuid
from collections.abc import Mapping
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from connection import admin_conninfo  # noqa: E402

from seeds.zones import seed_zones  # noqa: E402

SEED_NAMESPACE = uuid.UUID("8f0c5a52-3c1e-5d57-9a4b-6f1d2c3e4a5b")
DEFAULT_SEED_VEHICLES = 500
MAX_SEED_VEHICLES = 9999  # the synthetic plate has four digits


def vehicle_id(number: int) -> uuid.UUID:
    return uuid.uuid5(SEED_NAMESPACE, f"vehicle-{number}")


def device_id(number: int) -> uuid.UUID:
    return uuid.uuid5(SEED_NAMESPACE, f"device-{number}")


def plate(number: int) -> str:
    return f"SIM-{number:04d}"


def seed_vehicles(connection: psycopg.Connection, count: int) -> None:
    """Insert vehicles 1..count and their devices; rows that already exist are left alone."""
    if not 1 <= count <= MAX_SEED_VEHICLES:
        raise ValueError(f"SEED_VEHICLES must be between 1 and {MAX_SEED_VEHICLES}")
    numbers = range(1, count + 1)
    with connection.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO fleet.vehicles (id, plate) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            [(vehicle_id(n), plate(n)) for n in numbers],
        )
        cursor.executemany(
            "INSERT INTO fleet.devices (id, vehicle_id, label) VALUES (%s, %s, %s) "
            "ON CONFLICT DO NOTHING",
            [(device_id(n), vehicle_id(n), f"sim-device-{n:04d}") for n in numbers],
        )
    connection.commit()


def main(environ: Mapping[str, str] | None = None) -> None:
    environ = os.environ if environ is None else environ
    count = int(environ.get("SEED_VEHICLES", DEFAULT_SEED_VEHICLES))
    with psycopg.connect(admin_conninfo(environ)) as connection:
        seed_vehicles(connection, count)
        seed_zones(connection)
    print(f"seeded {count} vehicles with one device each and the zones")  # noqa: T201 - CLI output


if __name__ == "__main__":
    main()
