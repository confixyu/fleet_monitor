"""Device token verification and abuse case B1."""

import base64
import json
import time
import uuid

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from fleet.shared.security import DeviceIdentity, DeviceTokenVerifier, InvalidDeviceToken

ISSUER = "fleet-monitor"
AUDIENCE = "fleet-ingestion"
DEVICE_ID = uuid.UUID("7a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d")
VEHICLE_ID = uuid.UUID("6f1c2d3e-4b5a-4c7d-8e9f-0a1b2c3d4e5f")


def _pem_private(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def _pem_public(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )


DEVICE_KEY = Ed25519PrivateKey.generate()
OTHER_KEY = Ed25519PrivateKey.generate()


def _claims(**overrides: object) -> dict[str, object]:
    now = int(time.time())
    claims: dict[str, object] = {
        "sub": str(DEVICE_ID),
        "vid": str(VEHICLE_ID),
        "aud": AUDIENCE,
        "iss": ISSUER,
        "iat": now,
        "exp": now + 3600,
    }
    claims.update(overrides)
    return {k: v for k, v in claims.items() if v is not None}


def _token(key: Ed25519PrivateKey = DEVICE_KEY, **overrides: object) -> str:
    return jwt.encode(_claims(**overrides), _pem_private(key), algorithm="EdDSA")


@pytest.fixture
def verifier() -> DeviceTokenVerifier:
    return DeviceTokenVerifier(_pem_public(DEVICE_KEY), issuer=ISSUER, audience=AUDIENCE)


@pytest.mark.unit
def test_valid_token_yields_the_device_identity(verifier: DeviceTokenVerifier) -> None:
    assert verifier.verify(_token()) == DeviceIdentity(device_id=DEVICE_ID, vehicle_id=VEHICLE_ID)


def _b64(data: dict[str, object]) -> str:
    raw = json.dumps(data).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


@pytest.mark.unit
def test_alg_none_is_rejected(verifier: DeviceTokenVerifier) -> None:
    token = f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{_b64(_claims())}."

    with pytest.raises(InvalidDeviceToken):
        verifier.verify(token)


@pytest.mark.unit
def test_hs256_signed_with_the_public_key_is_rejected(verifier: DeviceTokenVerifier) -> None:
    # Algorithm confusion: HMAC keyed with the public key bytes.
    forged = jwt.encode(_claims(), b"x" * 32, algorithm="HS256")

    with pytest.raises(InvalidDeviceToken):
        verifier.verify(forged)


@pytest.mark.unit
@pytest.mark.parametrize(
    "token",
    [
        _token(exp=int(time.time()) - 10),
        _token(aud="fleet-dashboard"),
        _token(iss="someone-else"),
        _token(OTHER_KEY),
        _token(vid=None),
        _token(sub=None),
        _token(exp=None),
        _token(vid="not-a-uuid"),
    ],
    ids=[
        "expired",
        "wrong-audience",
        "wrong-issuer",
        "other-signing-key",
        "missing-vid",
        "missing-sub",
        "missing-exp",
        "malformed-vid",
    ],
)
def test_abusive_token_is_rejected(verifier: DeviceTokenVerifier, token: str) -> None:
    with pytest.raises(InvalidDeviceToken):
        verifier.verify(token)


@pytest.mark.unit
def test_garbage_is_rejected_without_leaking_the_token(verifier: DeviceTokenVerifier) -> None:
    with pytest.raises(InvalidDeviceToken) as excinfo:
        verifier.verify("not.a.jwt-secret-value")

    assert "secret-value" not in str(excinfo.value)
