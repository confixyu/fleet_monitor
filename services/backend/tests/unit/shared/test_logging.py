"""JSON logging drops sensitive keys (control D5)."""

import io
import json
import logging
import logging.config
from collections.abc import Iterator

import pytest
import uvicorn.config

from fleet.shared.logging import UVICORN_LOGGERS, bind_request_id, configure_logging, log_event


@pytest.fixture
def stream() -> Iterator[io.StringIO]:
    buffer = io.StringIO()
    configure_logging(service="ingestion", level="INFO", stream=buffer)
    yield buffer
    logging.getLogger().handlers.clear()
    for name in UVICORN_LOGGERS:
        logging.getLogger(name).handlers.clear()


def _lines(stream: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


@pytest.mark.unit
def test_event_has_the_standard_fields(stream: io.StringIO) -> None:
    bind_request_id("req-1")
    log_event(logging.getLogger("t"), "batch_accepted", accepted=3)

    (entry,) = _lines(stream)
    assert entry["event"] == "batch_accepted"
    assert entry["level"] == "INFO"
    assert entry["service"] == "ingestion"
    assert entry["request_id"] == "req-1"
    assert entry["accepted"] == 3
    assert str(entry["ts"]).endswith("+00:00")


@pytest.mark.unit
def test_event_with_coordinates_and_token_does_not_write_them(stream: io.StringIO) -> None:
    log_event(
        logging.getLogger("t"),
        "probe",
        lat=4.6533,
        lon=-74.0836,
        token="eyJhbGciOi.secret.sig",  # noqa: S106
        Authorization="Bearer eyJhbGciOi.secret.sig",
        nested={"lat": 1.0, "ok": 1},
        count=2,
    )

    raw = stream.getvalue()
    for leaked in ("4.6533", "-74.0836", "eyJhbGciOi", "Bearer"):
        assert leaked not in raw
    (entry,) = _lines(stream)
    assert entry["count"] == 2
    assert entry["nested"] == {"ok": 1}
    assert "lat" not in entry


@pytest.mark.unit
def test_exception_is_logged_as_type_and_origin_without_a_traceback(stream: io.StringIO) -> None:
    try:
        raise ValueError("boom")
    except ValueError:
        logging.getLogger("t").exception("failed")

    (entry,) = _lines(stream)
    assert entry["level"] == "ERROR"
    assert entry["exception_type"] == "ValueError"
    assert "traceback" not in entry
    assert str(entry["exception_origin"]).startswith("test_logging.py:")


@pytest.mark.unit
def test_exception_message_with_coordinates_never_reaches_the_log(stream: io.StringIO) -> None:
    lat, lon = 4.653312345, -74.083698765
    try:
        position = (lat, lon)
        raise ValueError(f"cannot store point lat={lat} lon={lon} {position}")
    except ValueError:
        logging.getLogger("t").exception("failed")

    raw = stream.getvalue()
    for leaked in (str(lat), str(lon), "cannot store"):
        assert leaked not in raw
    assert json.loads(raw)["exception_type"] == "ValueError"


@pytest.mark.unit
def test_uvicorn_loggers_use_the_same_json_formatter(stream: io.StringIO) -> None:
    # Uvicorn installs its own handlers when it builds its config; the factory then runs
    # `configure_logging`, which must take those loggers over.
    logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)
    configure_logging(service="ingestion", level="INFO", stream=stream)

    try:
        raise ValueError("lat=4.653312345")
    except ValueError:
        logging.getLogger("uvicorn.error").exception("Exception in ASGI application")
    logging.getLogger("uvicorn.access").info("GET /health 200")

    error_entry, access_entry = _lines(stream)
    assert error_entry["service"] == "ingestion"
    assert error_entry["exception_type"] == "ValueError"
    assert "4.653312345" not in stream.getvalue()
    assert access_entry["event"] == "GET /health 200"
    assert access_entry["service"] == "ingestion"
