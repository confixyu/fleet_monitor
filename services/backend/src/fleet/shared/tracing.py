"""Trace context propagation (W3C `traceparent`). No exporter: the header is only carried along."""

import re
from contextvars import ContextVar

TRACEPARENT_HEADER = "traceparent"
# version-trace_id-parent_id-flags, lower-case hex (W3C Trace Context, level 1).
_TRACEPARENT = re.compile(r"[0-9a-f]{2}-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}")

_traceparent: ContextVar[str | None] = ContextVar("traceparent", default=None)


def bind_traceparent(value: str | None) -> None:
    """Remember the incoming `traceparent` for this request; malformed values are dropped."""
    _traceparent.set(value if value is not None and _TRACEPARENT.fullmatch(value) else None)


def current_traceparent() -> str | None:
    return _traceparent.get()
