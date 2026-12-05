"""Adapts the shared EdDSA session signer to the `SessionIssuer` port."""

from fleet.fleet_api.domain.values import Principal
from fleet.shared.security import SessionIdentity, SessionTokenIssuer


class EdDsaSessionIssuer:
    def __init__(self, issuer: SessionTokenIssuer) -> None:
        self._issuer = issuer

    def issue(self, principal: Principal) -> str:
        return self._issuer.issue(
            SessionIdentity(principal.operator_id.value, principal.email, principal.role)
        )
