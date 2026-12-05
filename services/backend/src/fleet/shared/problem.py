"""RFC 9457 `application/problem+json` bodies, shared by the HTTP services. Never carries
internal detail (control B5).
"""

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
