"""`Login`: a correct login opens a session; the two failures are indistinguishable (B8)."""

import pytest

from fleet.fleet_api.application.use_cases.login import Login
from fleet.fleet_api.domain.errors import InvalidCredentials
from tests.fakes.fleet_api import (
    OPERATOR_EMAIL,
    OPERATOR_ID,
    OPERATOR_PASSWORD,
    FakeHasher,
    FakeOperators,
    FakeSessionIssuer,
)

pytestmark = pytest.mark.unit


def _login() -> tuple[Login, FakeHasher]:
    hasher = FakeHasher()
    return Login(FakeOperators(), hasher, FakeSessionIssuer()), hasher


async def test_a_correct_login_issues_a_session_for_the_operator() -> None:
    login, _ = _login()

    session = await login.execute(OPERATOR_EMAIL, OPERATOR_PASSWORD)

    assert session.token == f"session-of:{OPERATOR_ID.value}"
    assert session.principal.email == OPERATOR_EMAIL


async def test_the_email_is_matched_ignoring_case_and_spaces() -> None:
    login, _ = _login()

    session = await login.execute("  Operator@Example.COM ", OPERATOR_PASSWORD)

    assert session.principal.operator_id == OPERATOR_ID


async def _failure(login: Login, email: str, password: str) -> InvalidCredentials:
    with pytest.raises(InvalidCredentials) as excinfo:
        await login.execute(email, password)
    return excinfo.value


async def test_unknown_email_and_wrong_password_give_the_same_error() -> None:
    login, _ = _login()

    unknown = await _failure(login, "nobody@example.com", OPERATOR_PASSWORD)
    wrong = await _failure(login, OPERATOR_EMAIL, "wrong")

    assert type(unknown) is type(wrong)
    assert str(unknown) == str(wrong)


async def test_an_unknown_email_still_spends_a_password_check() -> None:
    login, hasher = _login()

    await _failure(login, "nobody@example.com", OPERATOR_PASSWORD)

    assert hasher.unknown_checks == 1
