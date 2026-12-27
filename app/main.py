from contextlib import asynccontextmanager

import redis.asyncio as redis
from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi_limiter import FastAPILimiter
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.__version__ import __version__
from app.api.endpoints.v1.api import api_router
from app.core.config import settings
from app.core.logging import configure_logging, get_logger

# Configure structured logging as early as possible so all subsequent
# module-level loggers (worker, services, etc.) inherit the config.
configure_logging()
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """
    Initialize infrastructure connections on startup; tear them down on shutdown.
    """
    logger.info("application_startup", environment=settings.ENVIRONMENT, version=__version__)

    r = redis.from_url(settings.REDIS_URL, encoding="utf-8", decode_responses=True)
    await FastAPILimiter.init(r)

    yield

    logger.info("application_shutdown")
    await r.close()


def get_application() -> FastAPI:
    """
    Factory pattern to initialize the FastAPI application.
    """
    _app = FastAPI(
        title=settings.PROJECT_NAME,
        version=__version__,
        lifespan=lifespan,
        # Hide docs in production
        docs_url=None if settings.ENVIRONMENT == "production" else "/docs",
        redoc_url=None if settings.ENVIRONMENT == "production" else "/redoc",
    )

    # CORS — must be registered before routers so it wraps all responses.
    # Never pair wildcard origins with allow_credentials=True (violates CORS spec).
    _app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials="*" not in settings.CORS_ORIGINS,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    _app.include_router(api_router, prefix=settings.API_V1_PREFIX)

    return _app


app = get_application()


@app.get("/health", tags=["System"])
async def health_check():
    """
    Liveness + readiness probe.

    Checks both the PostgreSQL database and the Redis broker. Returns HTTP 200
    only if all dependencies are reachable; otherwise returns HTTP 503 so
    orchestrators (Kubernetes, Docker, load balancers) stop routing traffic.
    """
    health = {"status": "ok", "version": __version__, "checks": {}}

    # --- Redis check ---
    try:
        r = redis.from_url(settings.REDIS_URL, encoding="utf-8", decode_responses=True)
        try:
            await r.ping()
        finally:
            await r.close()
        health["checks"]["redis"] = "ok"
    except Exception as exc:
        logger.error("health_check_redis_failed", error=str(exc))
        health["checks"]["redis"] = "error"
        health["status"] = "degraded"

    # --- Database check ---
    try:
        engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        finally:
            await engine.dispose()
        health["checks"]["database"] = "ok"
    except Exception as exc:
        logger.error("health_check_db_failed", error=str(exc))
        health["checks"]["database"] = "error"
        health["status"] = "degraded"

    http_status = (
        status.HTTP_200_OK
        if health["status"] == "ok"
        else status.HTTP_503_SERVICE_UNAVAILABLE
    )
    return JSONResponse(content=health, status_code=http_status)


@app.get("/", tags=["System"])
async def root():
    return {"status": "Quittung API is online", "version": __version__}