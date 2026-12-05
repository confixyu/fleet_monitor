"""Reads operator accounts (`auth.operators`) with the read-only `fleet_api` role."""

import asyncpg

from fleet.fleet_api.domain.values import OperatorAccount, OperatorId

_FIND_ENABLED = """
SELECT id, email, password_hash, role
FROM auth.operators
WHERE email = $1 AND disabled_at IS NULL
"""


class PostgresOperatorRepository:
    def __init__(self, pool: asyncpg.Pool, timeout_s: float) -> None:
        self._pool = pool
        self._timeout_s = timeout_s

    async def find_enabled_by_email(self, email: str) -> OperatorAccount | None:
        row = await self._pool.fetchrow(_FIND_ENABLED, email, timeout=self._timeout_s)
        if row is None:
            return None
        return OperatorAccount(
            OperatorId(row["id"]), row["email"], row["password_hash"], row["role"]
        )
