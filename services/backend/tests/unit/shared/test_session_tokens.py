"""Operator session tokens and abuse case B1 (a device token is never a session)."""

import base64
import json
import time
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from fleet.shared.security import (
    InvalidSessionToken,
    SessionIdentity,
    SessionTokenIssuer,
    SessionTokenVerifier,
)
from tests.fakes.clock import FixedClock
from tests.support.tokens import generate_key, mint_token, private_pem, public_pem

ISSUER = "fleet-monitor"
AUDIENCE = "fleet-dashboard"
TTL = timedelta(hours=8)
OPERATOR = SessionIdentity(
    operator_id=uuid.UUID("0193a6c2-1111-7000-8000-000000000001"),
    email="operator@example.com",
    role="operator",
)
SESSION_KEY = generate_key()
OTHER_KEY = generate_key()


def _issuer(
    key: Ed25519PrivateKey = SESSION_KEY, now: datetime | None = None
) -> SessionTokenIssuer:
    clock = FixedClock(now or datetime.now(UTC))
    return SessionTokenIssuer(private_pem(key), ISSUER, AUDIENCE, TTL, clock)


@pytest.fixture
def verifier() -> SessionTokenVerifier:
    return SessionTokenVerifier(public_pem(SESSION_KEY), ISSUER, AUDIENCE)


def _b64(data: dict[str, object]) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


@pytest.mark.unit
def test_an_issued_token_is_verified(verifier: SessionTokenVerifier) -> None:
    issued_at = datetime.now(UTC)
    verified = verifier.verify(_issuer(now=issued_at).issue(OPERATOR))

    assert verified.identity == OPERATOR
    assert verified.expires_at == (issued_at + TTL).replace(microsecond=0)


@pytest.mark.unit
def test_the_token_expires_after_the_configured_time(verifier: SessionTokenVerifier) -> None:
    token = _issuer().issue(OPERATOR)

    claims = jwt.decode(token, options={"verify_signature": False})

    assert claims["exp"] - claims["iat"] == int(TTL.total_seconds())
    assert claims["aud"] == AUDIENCE
    assert claims["iss"] == ISSUER


@pytest.mark.unit
def test_an_expired_token_is_rejected(verifier: SessionTokenVerifier) -> None:
    token = _issuer(now=datetime.now(UTC) - TTL - timedelta(minutes=1)).issue(OPERATOR)

    with pytest.raises(InvalidSessionToken) as excinfo:
        verifier.verify(token)

    assert excinfo.value.reason == "expired"


@pytest.mark.unit
def test_a_token_for_another_audience_is_rejected(verifier: SessionTokenVerifier) -> None:
    other = SessionTokenIssuer(
        private_pem(SESSION_KEY), ISSUER, "other-audience", TTL, FixedClock(datetime.now(UTC))
    )

    with pytest.raises(InvalidSessionToken):
        verifier.verify(other.issue(OPERATOR))


@pytest.mark.unit
def test_a_device_token_is_not_a_session(verifier: SessionTokenVerifier) -> None:
    # B1: even signed with the right key, the device audience must not open a session.
    device_token = mint_token(SESSION_KEY)

    with pytest.raises(InvalidSessionToken):
        verifier.verify(device_token)


@pytest.mark.unit
def test_alg_none_is_rejected(verifier: SessionTokenVerifier) -> None:
    now = int(time.time())
    claims = {"sub": str(OPERATOR.operator_id), "aud": AUDIENCE, "iss": ISSUER, "exp": now + 60}
    token = f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{_b64(claims)}."

    with pytest.raises(InvalidSessionToken):
        verifier.verify(token)


@pytest.mark.unit
def test_a_token_signed_with_another_key_is_rejected(verifier: SessionTokenVerifier) -> None:
    with pytest.raises(InvalidSessionToken):
        verifier.verify(_issuer(OTHER_KEY).issue(OPERATOR))


@pytest.mark.unit
def test_garbage_is_rejected_without_leaking_it(verifier: SessionTokenVerifier) -> None:
    with pytest.raises(InvalidSessionToken) as excinfo:
        verifier.verify("not.a.jwt-secret-value")

    assert "secret-value" not in str(excinfo.value)
