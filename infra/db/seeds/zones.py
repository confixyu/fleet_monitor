"""Idempotent seed: synthetic zones in Bogota, read from `zones.json`.

`zones.json` is the single source of the polygons: this loader writes them and the simulator
reads the same file, so stopped vehicles land inside a critical zone. Each zone has a fixed
id, so a rerun updates the row in place instead of duplicating it.
"""

import json
import sys
from pathlib import Path
from typing import Any

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ZONES_FILE = Path(__file__).resolve().parent / "zones.json"


def load_zones(path: Path) -> list[dict[str, Any]]:
    zones: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    return zones


def seed_zones(connection: psycopg.Connection, path: Path = ZONES_FILE) -> None:
    """Upsert every zone of the file; the file wins over manual edits of the same id."""
    rows = [
        (zone["id"], zone["name"], zone["zone_type"], json.dumps(zone["polygon"]))
        for zone in load_zones(path)
    ]
    with connection.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO fleet.zones (id, name, zone_type, area) "
            "VALUES (%s, %s, %s, ST_GeomFromGeoJSON(%s)::geography) "
            "ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, "
            "zone_type = EXCLUDED.zone_type, area = EXCLUDED.area",
            rows,
        )
    connection.commit()
