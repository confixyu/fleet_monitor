"""Routes of the ingestion service. They translate; business rules live in the domain."""

import logging

from fastapi import APIRouter, Request
from pydantic import ValidationError

from fleet.ingestion.domain.values import DeviceId, VehicleId
from fleet.ingestion.interfaces.http.dependencies import AcceptBatch, Device
from fleet.ingestion.interfaces.http.errors import ProblemError
from fleet.ingestion.interfaces.http.mappers import to_command
from fleet.ingestion.interfaces.http.problem import BAD_REQUEST, INVALID_BATCH
from fleet.ingestion.interfaces.http.schemas import BatchAcceptedOut, BatchIn, RejectedOut
from fleet.shared.logging import log_event

logger = logging.getLogger(__name__)
router = APIRouter()

_UNREADABLE_JSON = "json_invalid"


def _parse(raw: bytes) -> BatchIn:
    try:
        return BatchIn.model_validate_json(raw)
    except ValidationError as exc:
        unreadable = any(err["type"] == _UNREADABLE_JSON for err in exc.errors())
        raise ProblemError(BAD_REQUEST if unreadable else INVALID_BATCH) from None


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/v1/telemetry/batches", status_code=202, response_model=BatchAcceptedOut)
async def post_batch(
    request: Request, device: Device, accept_batch: AcceptBatch
) -> BatchAcceptedOut:
    # `Device` is resolved before this body runs, so the body is read only after the token was
    # verified; the lazy `BodyLimitMiddleware` reads, decompresses and bounds it at that moment.
    batch = _parse(await request.body())
    command = to_command(batch, VehicleId(device.vehicle_id), DeviceId(device.device_id))
    result = await accept_batch.execute(command)
    log_event(
        logger,
        "batch_accepted",
        batch_id=str(result.batch_id),
        vehicle_id=str(device.vehicle_id),
        accepted=len(result.accepted),
        rejected=len(result.rejected),
    )
    return BatchAcceptedOut(
        batch_id=result.batch_id,
        accepted=list(result.accepted),
        rejected=[RejectedOut(event_id=r.event_id, reason=r.reason.value) for r in result.rejected],
    )
