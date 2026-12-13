import pytest

from app.config import Config, MAX_IDLE_CONNS, MAX_IDLE_TIME_SECONDS, MAX_OPEN_CONNS
from app.db import create_pool, run_migrations


@pytest.fixture
async def pool():
    config = Config.from_env()
    connection_pool = await create_pool(config.db_url)
    try:
        yield connection_pool
    finally:
        await connection_pool.close()


async def test_tables_exist(pool):
    await run_migrations(pool)
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
        )
    names = {row["table_name"] for row in rows}
    assert {"users", "groups", "memberships", "messages"} <= names


async def test_index_exists(pool):
    await run_migrations(pool)
    async with pool.acquire() as conn:
        name = await conn.fetchval(
            "SELECT indexname FROM pg_indexes WHERE indexname = 'idx_messages_group_created'"
        )
    assert name == "idx_messages_group_created"


async def test_second_startup_is_noop(pool):
    await run_migrations(pool)
    async with pool.acquire() as conn:
        before = await conn.fetchval("SELECT COUNT(*) FROM schema_migrations")
        await run_migrations(pool)
        after = await conn.fetchval("SELECT COUNT(*) FROM schema_migrations")
    assert before == after == 4


def test_pool_limits_from_config():
    assert (MAX_OPEN_CONNS, MAX_IDLE_CONNS, MAX_IDLE_TIME_SECONDS) == (20, 10, 300)
