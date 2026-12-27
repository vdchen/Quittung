from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings

# Use NullPool during tests so per-test metadata drop_all/create_all never hits open pool locks
_engine_kwargs: dict = {"echo": settings.DEBUG, "future": True}
if settings.ENVIRONMENT == "testing":
    _engine_kwargs["poolclass"] = NullPool

engine = create_async_engine(settings.DATABASE_URL, **_engine_kwargs)
AsyncSessionLocal = async_sessionmaker(
    engine,
    expire_on_commit=False,
    class_=AsyncSession,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI async database session dependency."""
    async with AsyncSessionLocal() as session:
        yield session
