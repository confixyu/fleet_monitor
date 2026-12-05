"""Argon2id password checks. They are CPU-bound (tens of milliseconds): run off the event loop."""

import asyncio
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError


class Argon2PasswordHasher:
    def __init__(self) -> None:
        self._hasher = PasswordHasher()  # Argon2id with the library's current defaults
        # A hash nobody knows the password of: checking against it costs what a real check costs.
        self._unknown_hash = self._hasher.hash(secrets.token_urlsafe(32))

    async def verify(self, password_hash: str, password: str) -> bool:
        return await asyncio.to_thread(self._verify, password_hash, password)

    async def verify_unknown(self, password: str) -> None:
        await asyncio.to_thread(self._verify, self._unknown_hash, password)

    def _verify(self, password_hash: str, password: str) -> bool:
        try:
            return self._hasher.verify(password_hash, password)
        except (VerificationError, InvalidHashError):
            return False
