"""Role bootstrap and seeds against a real database (task 4.2)."""

import uuid
from pathlib import Path

import psycopg
import pytest
from argon2 import PasswordHasher

from tests.integration.conftest import TestDatabase
from tests.integration.db_tools import upgrade

from bootstrap_roles import bootstrap_roles  # isort: skip - resolved through db_tools' sys.path
from seeds.zones import ZONES_FILE, load_zones, seed_zones  # isort: skip
from seeds.operators import OperatorSeedError, seed_operator  # isort: skip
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


def _zone_types(connection: psycopg.Connection) -> dict[str, int]:
    rows = connection.execute(
        "SELECT zone_type, count(*) FROM fleet.zones GROUP BY zone_type"
    ).fetchall()
    return {str(kind): int(count) for kind, count in rows}


def test_zone_seed_has_the_expected_types_and_valid_polygons(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    with psycopg.connect(database.conninfo()) as connection:
        seed_zones(connection)
        assert _zone_types(connection) == {"critical": 3, "restricted": 1, "depot": 1}
        invalid = connection.execute(
            "SELECT count(*) FROM fleet.zones WHERE NOT ST_IsValid(area::geometry)"
        ).fetchone()
        # Every zone is a valid polygon, and at least two zones of different type overlap.
        overlapping = connection.execute(
            "SELECT count(*) FROM fleet.zones a JOIN fleet.zones b ON a.id < b.id "
            "AND a.zone_type <> b.zone_type AND ST_Intersects(a.area, b.area)"
        ).fetchone()

    assert invalid == (0,)
    assert overlapping is not None
    assert overlapping[0] >= 1


def test_seeding_zones_twice_does_not_duplicate(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    with psycopg.connect(database.conninfo()) as connection:
        seed_zones(connection)
        seed_zones(connection)
        assert _zone_types(connection) == {"critical": 3, "restricted": 1, "depot": 1}


def test_seeding_zones_again_restores_an_edited_zone(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    with psycopg.connect(database.conninfo()) as connection:
        seed_zones(connection)
        connection.execute("UPDATE fleet.zones SET name = 'edited'")
        connection.commit()
        seed_zones(connection)
        row = connection.execute("SELECT count(*) FROM fleet.zones WHERE name = 'edited'")
        assert row.fetchone() == (0,)


def test_zone_file_has_fixed_ids_and_closed_rings() -> None:
    zones = load_zones(ZONES_FILE)

    assert len({zone["id"] for zone in zones}) == len(zones)
    for zone in zones:
        uuid.UUID(zone["id"])
        ring = zone["polygon"]["coordinates"][0]
        assert zone["polygon"]["type"] == "Polygon"
        assert ring[0] == ring[-1]


# ---------------------------------------------------------------------------
# Operator seed and the `fleet_api` role (change `operator-dashboard`)
# ---------------------------------------------------------------------------
FLEET_API_PASSWORD = "fleet-api-secret"  # noqa: S105
OPERATOR_EMAIL = "Operator@Example.com"
OPERATOR_PASSWORD = "a-long-operator-password"  # noqa: S105


def _stored_operator(connection: psycopg.Connection) -> tuple[str, str]:
    row = connection.execute("SELECT email, password_hash FROM auth.operators").fetchone()
    assert row is not None
    return str(row[0]), str(row[1])


def test_operator_seed_stores_an_argon2id_hash_and_a_lowercase_email(
    database: TestDatabase,
) -> None:
    upgrade(database.sqlalchemy_url())

    with psycopg.connect(database.conninfo()) as connection:
        seed_operator(connection, OPERATOR_EMAIL, OPERATOR_PASSWORD)
        email, password_hash = _stored_operator(connection)

    assert email == "operator@example.com"
    assert password_hash.startswith("$argon2id$")
    assert OPERATOR_PASSWORD not in password_hash


def test_operator_seed_twice_keeps_one_operator_and_follows_a_password_change(
    database: TestDatabase,
) -> None:
    upgrade(database.sqlalchemy_url())

    with psycopg.connect(database.conninfo()) as connection:
        seed_operator(connection, OPERATOR_EMAIL, OPERATOR_PASSWORD)
        seed_operator(connection, OPERATOR_EMAIL, "another-long-password")
        count = connection.execute("SELECT count(*) FROM auth.operators").fetchone()
        _, password_hash = _stored_operator(connection)

    assert count == (1,)
    assert PasswordHasher().verify(password_hash, "another-long-password")


@pytest.mark.parametrize("password", ["", "   "])
def test_operator_seed_fails_clearly_without_a_password(
    database: TestDatabase, password: str
) -> None:
    upgrade(database.sqlalchemy_url())

    with (
        psycopg.connect(database.conninfo()) as connection,
        pytest.raises(OperatorSeedError, match="SEED_OPERATOR_PASSWORD"),
    ):
        seed_operator(connection, OPERATOR_EMAIL, password)

    with psycopg.connect(database.conninfo()) as connection:
        assert connection.execute("SELECT count(*) FROM auth.operators").fetchone() == (0,)


def test_operator_seed_fails_clearly_without_an_email(database: TestDatabase) -> None:
    upgrade(database.sqlalchemy_url())

    with (
        psycopg.connect(database.conninfo()) as connection,
        pytest.raises(OperatorSeedError, match="SEED_OPERATOR_EMAIL"),
    ):
        seed_operator(connection, "", OPERATOR_PASSWORD)


def test_fleet_api_can_log_in_after_the_bootstrap_and_has_the_timeout(
    database: TestDatabase,
) -> None:
    upgrade(database.sqlalchemy_url())
    with psycopg.connect(database.conninfo()) as connection:
        seed_operator(connection, OPERATOR_EMAIL, OPERATOR_PASSWORD)

    bootstrap_roles(database.conninfo(), {"fleet_api": FLEET_API_PASSWORD})

    with psycopg.connect(database.conninfo("fleet_api", FLEET_API_PASSWORD)) as api:
        assert api.execute("SHOW statement_timeout").fetchone() == ("5s",)
        _, password_hash = _stored_operator(api)
    assert password_hash.startswith("$argon2id$")
