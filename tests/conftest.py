import logging
from collections.abc import AsyncGenerator

import pytest_asyncio
import redis.asyncio as redis
from fastapi_limiter import FastAPILimiter
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import app.models  # noqa: F401
from app.core.config import settings
from app.db.base import Base
from app.db.utils import create_db_if_not_exists
from app.main import app

# Use the pre-configured settings which already handles .env.test selection
TEST_DATABASE_URL = settings.DATABASE_URL

test_engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
TestSessionLocal = async_sessionmaker(
    test_engine, expire_on_commit=False, class_=AsyncSession
)

logger = logging.getLogger(__name__)


@pytest_asyncio.fixture(scope="session", autouse=True)
async def setup_db():
    """Create all tables once before the test session; drop them after."""
    await create_db_if_not_exists(TEST_DATABASE_URL)

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Initialize FastAPILimiter for tests
    r = redis.from_url(settings.REDIS_URL, encoding="utf-8", decode_responses=True)
    await FastAPILimiter.init(r)

    yield
    await r.close()

    # SAFETY SHIELD: Only drop tables if we are 100% sure we are in a test database
    if "test" in settings.DATABASE_URL.lower():
        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
    else:
        logger.warning("Skipping database cleanup: Not a test database URL.")


@pytest_asyncio.fixture(autouse=True)
async def clean_db():
    """Wipe all tables before each test to ensure isolation."""
    is_test_db = "test" in settings.DATABASE_URL.lower() or settings.ENVIRONMENT == "testing"

    if is_test_db:
        async with test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        if FastAPILimiter.redis is not None:
            limiter_keys = [k async for k in FastAPILimiter.redis.scan_iter("fastapi-limiter*")]
            if limiter_keys:
                await FastAPILimiter.redis.delete(*limiter_keys)
    yield


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """Provide a transactional test session."""
    async with TestSessionLocal() as session:
        yield session
        await session.close()


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    """HTTP test client wired directly to the FastAPI ASGI app."""
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as ac:
        yield ac