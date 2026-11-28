import os
from datetime import UTC, datetime

import pytest

from alerting_bots.store import AlertState, PostgresStore

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(URL is None, reason="TEST_DATABASE_URL not set")


async def test_roundtrip_and_upsert():
    store = PostgresStore(URL)
    await store.setup()
    try:
        async with store.session("fp-test") as session:
            await session.put(AlertState("fp-test", "c", "m1", "firing", datetime.now(UTC)))
        async with store.session("fp-test") as session:
            state = await session.get()
            assert state.message_id == "m1"
            await session.put(AlertState("fp-test", "c", "m2", "resolved", datetime.now(UTC)))
        async with store.session("fp-test") as session:
            state = await session.get()
            assert (state.message_id, state.status) == ("m2", "resolved")
    finally:
        await store.close()


async def test_kv_roundtrip():
    store = PostgresStore(URL)
    await store.setup()
    try:
        assert await store.get_kv("missing") is None
        await store.set_kv("k", "1")
        await store.set_kv("k", "2")
        assert await store.get_kv("k") == "2"
    finally:
        await store.close()
