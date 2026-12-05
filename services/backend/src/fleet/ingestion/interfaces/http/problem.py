"""Problems specific to the ingestion service (the generic type lives in `fleet.shared.problem`)."""

from fleet.shared.problem import Problem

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
