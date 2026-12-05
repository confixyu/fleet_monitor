"""Use case: an operator proves who they are and receives a session."""

from dataclasses import dataclass

from fleet.fleet_api.application.ports import OperatorRepository, PasswordHasher, SessionIssuer
from fleet.fleet_api.domain.errors import InvalidCredentials
from fleet.fleet_api.domain.values import Principal, normalize_email


@dataclass(frozen=True, slots=True)
class OperatorSession:
    token: str
    principal: Principal


class Login:
    def __init__(
        self, operators: OperatorRepository, hasher: PasswordHasher, issuer: SessionIssuer
    ) -> None:
        self._operators = operators
        self._hasher = hasher
        self._issuer = issuer

    async def execute(self, email: str, password: str) -> OperatorSession:
        """Return the session, or raise `InvalidCredentials` for any failure (B8)."""
        account = await self._operators.find_enabled_by_email(normalize_email(email))
        if account is None:
            await self._hasher.verify_unknown(password)
            raise InvalidCredentials
        if not await self._hasher.verify(account.password_hash, password):
            raise InvalidCredentials
        principal = Principal(account.operator_id, account.email, account.role)
        return OperatorSession(self._issuer.issue(principal), principal)
