import secrets
import uuid
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
import redis.asyncio as redis

from app.core.config import settings

REFRESH_COOKIE_NAME = "quittung_refresh_token"
_REVOKED_PREFIX = "revoked_refresh_jti:"


def hash_password(plain_password: str) -> str:
    salt = bcrypt.gensalt(rounds=12 if settings.ENVIRONMENT == "production" else 4)
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            hashed_password.encode("utf-8"),
        )
    except ValueError:
        return False


def create_access_token(user_id: int, email: str) -> str:
    now = datetime.now(UTC)
    expire = now + timedelta(minutes=settings.JWT_ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": str(user_id),
        "email": email,
        "type": "access",
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_refresh_token(user_id: int) -> tuple[str, str, int]:
    now = datetime.now(UTC)
    ttl_seconds = settings.JWT_REFRESH_TOKEN_EXPIRE_DAYS * 86_400
    expire = now + timedelta(seconds=ttl_seconds)
    jti = uuid.uuid4().hex
    payload = {
        "sub": str(user_id),
        "type": "refresh",
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    token = jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return token, jti, ttl_seconds


def decode_jwt_token(token: str, expected_type: str) -> dict:
    payload = jwt.decode(
        token,
        settings.JWT_SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
    )
    if payload.get("type") != expected_type:
        raise jwt.InvalidTokenError(f"Expected {expected_type} token")
    return payload


async def revoke_refresh_jti(jti: str, ttl_seconds: int) -> None:
    r = redis.from_url(settings.REDIS_URL, encoding="utf-8", decode_responses=True)
    try:
        await r.setex(f"{_REVOKED_PREFIX}{jti}", max(ttl_seconds, 60), "1")
    finally:
        await r.close()


async def is_refresh_jti_revoked(jti: str) -> bool:
    r = redis.from_url(settings.REDIS_URL, encoding="utf-8", decode_responses=True)
    try:
        val = await r.get(f"{_REVOKED_PREFIX}{jti}")
        return val is not None
    finally:
        await r.close()


def generate_telegram_link_code(length: int = 8) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))
