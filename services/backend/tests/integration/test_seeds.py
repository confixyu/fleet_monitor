"""Role bootstrap and seeds against a real database (task 4.2)."""

import uuid
from pathlib import Path

import psycopg
import pytest

from tests.integration.conftest import TestDatabase
from tests.integration.db_tools import upgrade

from bootstrap_roles import bootstrap_roles  # isort: skip - resolved through db_tools' sys.path
from seeds.vehicles import device_id, plate, seed_vehicles, vehicle_id  # isort: skip

pytestmark = pytest.mark.integration

SEEDED = 5
# Quotes and backslashes: the password must be escaped, not concatenated.
PROCESSOR_PASSWORD = "p'ro\"c\\essor-secret"  # noqa: S105
VERIFY_PASSWORD = "verify-secret"  # noqa: S105


def _vehicles(connection: psycopg.Connection) -> int:
    row = connection.execute("SELECT count(*) FROM fleet.vehicles").fetchone()
    assert row is not None
    return int(row[0])


def _devices(connection: psycopg.Connection) -> int:
    row = connection.execute("SELECT count(*) FROM fleet.devices").fetchone()
    assert row is not None
    return int(row[0])


def test_seeding_twice_does_not_duplicate(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    with psycopg.connect(database.conninfo()) as connection:
        seed_vehicles(connection, SEEDED)
        seed_vehicles(connection, SEEDED)
        assert _vehicles(connection) == SEEDED
        assert _devices(connection) == SEEDED


def test_seed_ids_are_deterministic_and_devices_belong_to_their_vehicle(
    database: TestDatabase,
) -> None:
    upgrade(database.sqlalchemy_url())

    with psycopg.connect(database.conninfo()) as connection:
        seed_vehicles(connection, SEEDED)
        row = connection.execute(
            "SELECT v.id, v.plate, d.id FROM fleet.devices d JOIN fleet.vehicles v "
            "ON v.id = d.vehicle_id WHERE v.plate = %s",
            (plate(3),),
        ).fetchone()

    assert row == (vehicle_id(3), "SIM-0003", device_id(3))
    assert isinstance(row[0], uuid.UUID)
    assert vehicle_id(3) == vehicle_id(3) != vehicle_id(4)


def test_seeding_more_vehicles_later_keeps_the_existing_ones(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    with psycopg.connect(database.conninfo()) as connection:
        seed_vehicles(connection, SEEDED)
        seed_vehicles(connection, SEEDED + 3)
        assert _vehicles(connection) == SEEDED + 3


@pytest.mark.parametrize("count", [0, 10_000])
def test_seed_count_out_of_range_is_rejected(database: TestDatabase, count: int) -> None:
    upgrade(database.sqlalchemy_url())

    with (
        psycopg.connect(database.conninfo()) as connection,
        pytest.raises(ValueError, match="SEED_VEHICLES"),
    ):
        seed_vehicles(connection, count)


def test_service_roles_can_log_in_after_the_bootstrap(
    database: TestDatabase, tmp_path: Path
) -> None:
    upgrade(database.sqlalchemy_url())
    with psycopg.connect(database.conninfo()) as connection:
        seed_vehicles(connection, SEEDED)

    bootstrap_roles(
        database.conninfo(),
        {"processor_rw": PROCESSOR_PASSWORD, "verify_ro": VERIFY_PASSWORD},
    )

    with psycopg.connect(database.conninfo("processor_rw", PROCESSOR_PASSWORD)) as processor:
        assert _vehicles(processor) == SEEDED
        # D3: the timeout of the role applies to a real login.
        assert processor.execute("SHOW statement_timeout").fetchone() == ("30s",)
    with psycopg.connect(database.conninfo("verify_ro", VERIFY_PASSWORD)) as verify:
        assert _devices(verify) == SEEDED
        assert verify.execute("SHOW statement_timeout").fetchone() == ("1min",)


def test_a_wrong_password_is_refused(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())
    bootstrap_roles(database.conninfo(), {"verify_ro": VERIFY_PASSWORD})

    with pytest.raises(psycopg.OperationalError):
        psycopg.connect(database.conninfo("verify_ro", "wrong"))


def test_only_service_roles_can_be_bootstrapped(database: TestDatabase) -> None:
    with pytest.raises(ValueError, match="not a service role"):
        bootstrap_roles(database.conninfo(), {"postgres": "x"})
