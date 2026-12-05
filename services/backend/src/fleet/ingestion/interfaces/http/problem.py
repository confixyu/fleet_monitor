"""RFC 9457 `application/problem+json` bodies. Never carries internal detail (control B5)."""

import json
from dataclasses import dataclass
from typing import Any

PROBLEM_CONTENT_TYPE = "application/problem+json"
_TYPE_PREFIX = "https://fleet-monitor.example/problems/"


@dataclass(frozen=True, slots=True)
class Problem:
    slug: str
    title: str
    status: int

    def body(self, request_id: str | None, extra: dict[str, Any] | None = None) -> bytes:
        document: dict[str, Any] = {
            "type": f"{_TYPE_PREFIX}{self.slug}",
            "title": self.title,
            "status": self.status,
            "request_id": request_id,
            **(extra or {}),
        }
        return json.dumps(document).encode()


BAD_REQUEST = Problem("bad-request", "Unreadable request body", 400)
UNAUTHORIZED = Problem("unauthorized", "Authentication required", 401)
REQUEST_TIMEOUT = Problem("request-timeout", "Request body not received in time", 408)
PAYLOAD_TOO_LARGE = Problem("payload-too-large", "Request body too large", 413)
UNSUPPORTED_MEDIA_TYPE = Problem("unsupported-media-type", "Unsupported media type", 415)
INVALID_BATCH = Problem("invalid-batch", "Request does not satisfy the contract", 422)
ALL_POINTS_REJECTED = Problem("all-points-rejected", "Every point was rejected", 422)
INTERNAL_ERROR = Problem("internal-error", "Internal server error", 500)
BROKER_UNAVAILABLE = Problem("broker-unavailable", "Event bus unavailable, retry later", 503)
NOT_FOUND = Problem("not-found", "Resource not found", 404)
METHOD_NOT_ALLOWED = Problem("method-not-allowed", "Method not allowed", 405)
