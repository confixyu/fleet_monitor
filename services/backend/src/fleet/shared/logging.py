"""Structured JSON logging on the standard library. Sensitive keys are never written (D5)."""

import json
import logging
import sys
import traceback
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, TextIO

# Keys that must never reach a log line (compared in lower case).
SENSITIVE_KEYS = frozenset(
    {
        "lat",
        "lon",
        "latitude",
        "longitude",
        "position",
        "token",
        "authorization",
        "cookie",
        "password",
        "secret",
        "api_key",
        "body",
        "payload",
    }
)

UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")
_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
_FIELDS_ATTR = "fields"


def bind_request_id(request_id: str | None) -> None:
    """Attach the request id to every log line of the current context."""
    _request_id.set(request_id)


def current_request_id() -> str | None:
    """The request id bound to the current context, if any."""
    return _request_id.get()


def scrub(value: Any) -> Any:
    """Return `value` without sensitive keys, recursively."""
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items() if str(k).lower() not in SENSITIVE_KEYS}
    if isinstance(value, list | tuple):
        return [scrub(v) for v in value]
    return value


def _origin(tb: TracebackType | None) -> str | None:
    """Where the exception was raised, as `file.py:line in function`; no values, no source."""
    frames = traceback.extract_tb(tb)
    if not frames:
        return None
    innermost = frames[-1]
    return f"{Path(innermost.filename).name}:{innermost.lineno} in {innermost.name}"


class JsonFormatter(logging.Formatter):
    """Formats a record as one JSON object per line."""

    def __init__(self, service: str) -> None:
        super().__init__()
        self._service = service

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "service": self._service,
            "event": record.getMessage(),
            "request_id": _request_id.get(),
        }
        entry.update(scrub(getattr(record, _FIELDS_ATTR, {})))
        if record.exc_info and record.exc_info[0] is not None:
            # Never the message or the formatted traceback: exception text and source lines can
            # carry coordinates, tokens or payload fragments, which the key filter cannot see.
            entry["exception_type"] = record.exc_info[0].__name__
            entry["exception_origin"] = _origin(record.exc_info[2])
        return json.dumps(entry, default=str)


def configure_logging(service: str, level: str = "INFO", stream: TextIO | None = None) -> None:
    """Route the root logger to a JSON handler. Called once from `bootstrap`."""
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    _adopt_uvicorn_loggers()


def _adopt_uvicorn_loggers() -> None:
    """Make uvicorn's own loggers use the JSON handler (and its filtering) through the root.

    Uvicorn builds its logging configuration when the server starts and loads the application
    factory afterwards, so doing this from the factory wins.
    """
    for name in UVICORN_LOGGERS:
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True


def log_event(
    logger: logging.Logger,
    event: str,
    level: int = logging.INFO,
    **fields: Any,
) -> None:
    """Emit a structured event; `fields` become top-level JSON keys (minus sensitive ones)."""
    logger.log(level, event, extra={_FIELDS_ATTR: fields})
