import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime


@dataclass
class AlertState:
    fingerprint: str
    channel_id: str
    message_id: str
    status: str
    last_sent: datetime


class MemorySession:
    def __init__(self, data: dict[str, AlertState], fingerprint: str):
        self._data = data
        self._fingerprint = fingerprint

    async def get(self) -> AlertState | None:
        return self._data.get(self._fingerprint)

    async def put(self, state: AlertState) -> None:
        self._data[self._fingerprint] = state


class MemoryStore:
    def __init__(self):
        self._data: dict[str, AlertState] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._kv: dict[str, str] = {}

    async def setup(self) -> None:
        pass

    async def get_kv(self, key: str) -> str | None:
        return self._kv.get(key)

    async def set_kv(self, key: str, value: str) -> None:
        self._kv[key] = value

    async def close(self) -> None:
        pass

    @asynccontextmanager
    async def session(self, fingerprint: str) -> AsyncIterator[MemorySession]:
        lock = self._locks.setdefault(fingerprint, asyncio.Lock())
        async with lock:
            yield MemorySession(self._data, fingerprint)


SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (key text PRIMARY KEY, value text NOT NULL);
CREATE TABLE IF NOT EXISTS alert_state (
    fingerprint text PRIMARY KEY,
    channel_id text NOT NULL,
    message_id text NOT NULL,
    status text NOT NULL,
    last_sent timestamptz NOT NULL
)
"""


class PostgresSession:
    def __init__(self, conn, fingerprint: str):
        self._conn = conn
        self._fingerprint = fingerprint

    async def get(self) -> AlertState | None:
        cursor = await self._conn.execute(
            "SELECT fingerprint, channel_id, message_id, status, last_sent "
            "FROM alert_state WHERE fingerprint = %s",
            (self._fingerprint,),
        )
        row = await cursor.fetchone()
        return AlertState(*row) if row else None

    async def put(self, state: AlertState) -> None:
        await self._conn.execute(
            "INSERT INTO alert_state (fingerprint, channel_id, message_id, status, last_sent) "
            "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (fingerprint) DO UPDATE SET "
            "channel_id = EXCLUDED.channel_id, message_id = EXCLUDED.message_id, "
            "status = EXCLUDED.status, last_sent = EXCLUDED.last_sent",
            (state.fingerprint, state.channel_id, state.message_id, state.status, state.last_sent),
        )


class PostgresStore:
    def __init__(self, url: str):
        from psycopg_pool import AsyncConnectionPool

        self._pool = AsyncConnectionPool(url, min_size=1, max_size=5, open=False)

    async def setup(self) -> None:
        await self._pool.open()
        async with self._pool.connection() as conn:
            await conn.execute(SCHEMA)

    async def close(self) -> None:
        await self._pool.close()

    async def get_kv(self, key: str) -> str | None:
        async with self._pool.connection() as conn:
            cursor = await conn.execute("SELECT value FROM kv WHERE key = %s", (key,))
            row = await cursor.fetchone()
            return row[0] if row else None

    async def set_kv(self, key: str, value: str) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(
                "INSERT INTO kv (key, value) VALUES (%s, %s) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
                (key, value),
            )

    @asynccontextmanager
    async def session(self, fingerprint: str) -> AsyncIterator[PostgresSession]:
        async with self._pool.connection() as conn, conn.transaction():
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (fingerprint,)
            )
            yield PostgresSession(conn, fingerprint)
