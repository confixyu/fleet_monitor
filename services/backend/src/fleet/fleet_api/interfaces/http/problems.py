"""The problems `fleet_api` answers with (RFC 9457 type in `fleet.shared.problem`)."""

from fleet.shared.problem import Problem

UNAUTHORIZED = Problem("unauthorized", "Authentication required", 401)
INVALID_CREDENTIALS = Problem("invalid-credentials", "Invalid email or password", 401)
FORBIDDEN = Problem("forbidden", "Request origin not allowed", 403)
NOT_FOUND = Problem("not-found", "Resource not found", 404)
METHOD_NOT_ALLOWED = Problem("method-not-allowed", "Method not allowed", 405)
PAYLOAD_TOO_LARGE = Problem("payload-too-large", "Request body too large", 413)
INVALID_REQUEST = Problem("invalid-request", "Request does not satisfy the contract", 422)
TOO_MANY_REQUESTS = Problem("too-many-requests", "Too many attempts, retry later", 429)
INTERNAL_ERROR = Problem("internal-error", "Internal server error", 500)
FEED_UNAVAILABLE = Problem("feed-unavailable", "Live feed unavailable, retry later", 503)
