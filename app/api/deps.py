import secrets

import jwt
from fastapi import Depends, HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.security.api_key import APIKeyHeader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import decode_jwt_token
from app.db.session import get_db
from app.models.user import User

api_key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    scheme_name="API Key Authentication",
    description="Your Quittung API Key (set via API_KEY in .env)",
)

bearer_scheme = HTTPBearer(auto_error=False)


async def get_api_key(api_key: str | None = Security(api_key_header)) -> str:
    """
    Dependency that validates the X-API-Key header in constant time.
    """
    if not settings.API_KEY:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="API Key is not configured on the server",
        )

    if api_key and secrets.compare_digest(api_key, settings.API_KEY):
        return api_key

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Could not validate API Key",
    )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    Validate Bearer JWT access token and load the active User.
    """
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_jwt_token(credentials.credentials, expected_type="access")
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    user = (
        await db.execute(select(User).where(User.id == user_id, User.is_active.is_(True)))
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


async def get_user_or_api_key(
    credentials: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
    api_key: str | None = Security(api_key_header),
    db: AsyncSession = Depends(get_db),
) -> User | None:
    """
    Hybrid auth dependency for endpoints shared between the Web Personal Cabinet
    (JWT Bearer) and machine-to-machine REST clients (X-API-Key).
    """
    if credentials and credentials.credentials:
        return await get_current_user(credentials=credentials, db=db)
    await get_api_key(api_key=api_key)
    return None
