"""HTTP schemas (Pydantic lives only in `interfaces`).

Structure, types and extra fields are checked here and answer `422`. Ranges and time rules
are judged per point by the domain so that a bad point does not sink the whole batch.
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

# Defined by the `telemetry-batch.v1` contract (ADR-012); changing it needs a `v2`.
MAX_POINTS_PER_BATCH = 500


class _Strict(BaseModel):
    # strict: no coercion ("4.6" is not a number, 1.7e9 is not a date), as the JSON Schema says.
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class PointIn(_Strict):
    event_id: uuid.UUID
    recorded_at: datetime
    lat: float
    lon: float
    accuracy_m: float | None = None
    speed_kmh: float | None = None
    heading_deg: float | None = None
    battery_pct: int | None = None


class BatchIn(_Strict):
    """`telemetry-batch.v1`. It has no `vehicle_id`: the vehicle comes from the token."""

    batch_id: uuid.UUID
    device_sent_at: datetime
    points: list[PointIn] = Field(min_length=1, max_length=MAX_POINTS_PER_BATCH)


class RejectedOut(_Strict):
    event_id: uuid.UUID
    reason: str


class BatchAcceptedOut(_Strict):
    batch_id: uuid.UUID
    accepted: list[uuid.UUID]
    rejected: list[RejectedOut]
