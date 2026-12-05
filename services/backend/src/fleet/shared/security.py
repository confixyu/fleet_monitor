"""Device token verification (ADR-017). Only the public key lives in the services."""

import uuid
from dataclasses import dataclass

import jwt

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
