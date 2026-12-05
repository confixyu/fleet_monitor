"""Helpers that mint device tokens for tests (the real minting script lives in `scripts/`)."""

import time
import uuid

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ISSUER = "fleet-monitor"
AUDIENCE = "fleet-ingestion"
DEVICE_ID = uuid.UUID("7a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d")
VEHICLE_ID = uuid.UUID("6f1c2d3e-4b5a-4c7d-8e9f-0a1b2c3d4e5f")
TOKEN_TTL_S = 3600


def generate_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


def public_pem(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def private_pem(key: Ed25519PrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def mint_token(key: Ed25519PrivateKey, **overrides: object) -> str:
    now = int(time.time())
    claims: dict[str, object] = {
        "sub": str(DEVICE_ID),
        "vid": str(VEHICLE_ID),
        "aud": AUDIENCE,
        "iss": ISSUER,
        "iat": now,
        "exp": now + TOKEN_TTL_S,
    }
    claims.update(overrides)
    payload = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(payload, private_pem(key), "EdDSA")
