"""Ports of the HTTP transport: what the routes need from the session and the login throttle."""

from typing import Protocol

from fleet.shared.security import VerifiedSession


class SessionVerifier(Protocol):
    def verify(self, token: str) -> VerifiedSession:
        """The session proven by `token`; raises `InvalidSessionToken` otherwise."""
        ...


class LoginLimiter(Protocol):
    @property
    def retry_after_s(self) -> int:
        """Seconds a refused client should wait before trying again."""
        ...

    def allow(self, key: str) -> bool:
        """Record an attempt of `key`; False when its budget is used."""
        ...
