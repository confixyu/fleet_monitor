"""Typed errors of Fleet Operations; `interfaces` translates them to HTTP."""


class InvalidCredentials(Exception):  # noqa: N818 - a domain outcome, translated to HTTP 401
    """Wrong email or wrong password. Deliberately one error: B8 forbids telling them apart."""

    def __init__(self) -> None:
        super().__init__("invalid credentials")
