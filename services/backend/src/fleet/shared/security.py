"""Device and session token handling (ADR-017). Only `fleet-api` holds a private key (sessions)."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from fleet.shared.clock import Clock

# Allowlist of one: never accept `none`, HS* or any other algorithm.
_ALGORITHMS = ["EdDSA"]
_REQUIRED_CLAIMS = ["exp", "aud", "iss", "sub", "vid"]


class InvalidDeviceToken(Exception):
    """The token is missing, malformed, expired or not issued for this service.

    `reason` is a short machine-readable code that is safe to log.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class DeviceIdentity:
    """Who sent a batch, as proven by the token (never by the request body)."""

    device_id: uuid.UUID
    vehicle_id: uuid.UUID


class DeviceTokenVerifier:
    """Verifies EdDSA device JWTs with mandatory `exp`, `aud` and `iss`."""

    def __init__(self, public_key_pem: bytes, issuer: str, audience: str) -> None:
        self._public_key = public_key_pem
        self._issuer = issuer
        self._audience = audience

    def verify(self, token: str) -> DeviceIdentity:
        try:
            claims = jwt.decode(
                token,
                self._public_key,
                algorithms=_ALGORITHMS,
                audience=self._audience,
                issuer=self._issuer,
                options={"require": _REQUIRED_CLAIMS},
            )
        except jwt.ExpiredSignatureError:
            raise InvalidDeviceToken("expired") from None
        except jwt.InvalidTokenError:
            raise InvalidDeviceToken("invalid") from None
        try:
            return DeviceIdentity(
                device_id=uuid.UUID(str(claims["sub"])),
                vehicle_id=uuid.UUID(str(claims["vid"])),
            )
        except ValueError:
            raise InvalidDeviceToken("malformed_claims") from None


_SESSION_REQUIRED_CLAIMS = ["exp", "aud", "iss", "sub", "email", "role"]


class InvalidSessionToken(Exception):
    """The session token is missing, malformed, expired or not issued for the dashboard.

    `reason` is a short machine-readable code that is safe to log.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class SessionIdentity:
    """Who an operator session belongs to, as proven by the token."""

    operator_id: uuid.UUID
    email: str
    role: str


@dataclass(frozen=True, slots=True)
class VerifiedSession:
    """A verified session token: who it belongs to and when it stops being valid."""

    identity: SessionIdentity
    expires_at: datetime


class SessionTokenIssuer:
    """Signs EdDSA operator sessions. The private key lives only in `fleet-api`."""

    def __init__(
        self, private_key_pem: bytes, issuer: str, audience: str, ttl: timedelta, clock: Clock
    ) -> None:
        self._private_key = private_key_pem
        self._issuer = issuer
        self._audience = audience
        self._ttl = ttl
        self._clock = clock

    def issue(self, identity: SessionIdentity) -> str:
        issued_at = self._clock.now()
        claims = {
            "sub": str(identity.operator_id),
            "email": identity.email,
            "role": identity.role,
            "aud": self._audience,
            "iss": self._issuer,
            "iat": int(issued_at.timestamp()),
            "exp": int((issued_at + self._ttl).timestamp()),
        }
        return jwt.encode(claims, self._private_key, algorithm=_ALGORITHMS[0])


class SessionTokenVerifier:
    """Verifies EdDSA operator sessions; a device token fails on its audience."""

    def __init__(self, public_key_pem: bytes, issuer: str, audience: str) -> None:
        self._public_key = public_key_pem
        self._issuer = issuer
        self._audience = audience

    def verify(self, token: str) -> VerifiedSession:
        try:
            claims = jwt.decode(
                token,
                self._public_key,
                algorithms=_ALGORITHMS,
                audience=self._audience,
                issuer=self._issuer,
                options={"require": _SESSION_REQUIRED_CLAIMS},
            )
        except jwt.ExpiredSignatureError:
            raise InvalidSessionToken("expired") from None
        except jwt.InvalidTokenError:
            raise InvalidSessionToken("invalid") from None
        try:
            identity = SessionIdentity(
                operator_id=uuid.UUID(str(claims["sub"])),
                email=str(claims["email"]),
                role=str(claims["role"]),
            )
            return VerifiedSession(identity, datetime.fromtimestamp(int(claims["exp"]), UTC))
        except (ValueError, OverflowError, OSError):
            raise InvalidSessionToken("malformed_claims") from None
