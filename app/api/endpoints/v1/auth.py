from datetime import UTC, datetime, timedelta

import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from fastapi_limiter.depends import RateLimiter
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.security import (
    REFRESH_COOKIE_NAME,
    create_access_token,
    create_refresh_token,
    decode_jwt_token,
    generate_telegram_link_code,
    hash_password,
    is_refresh_jti_revoked,
    revoke_refresh_jti,
    verify_password,
)
from app.db.session import get_db
from app.models.user import TelegramLinkCode, User
from app.schemas.auth import (
    AuthTokenResponse,
    LoginRequest,
    RegisterRequest,
    TelegramLinkCodeResponse,
    UserReadSchema,
    UserUpdateRequest,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _set_refresh_cookie(response: Response, refresh_token: str, ttl_seconds: int) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=settings.ENVIRONMENT == "production",
        samesite="lax",
        max_age=ttl_seconds,
        path="/",
    )


@router.post(
    "/register",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(RateLimiter(times=10, seconds=60))],
)
async def register_user(
    payload: RegisterRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    normalized_email = payload.email.strip().lower()
    existing = (
        await db.execute(select(User).where(User.email == normalized_email))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    user = User(
        email=normalized_email,
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name.strip() if payload.full_name else None,
        tax_profile="employee",
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    access_token = create_access_token(user.id, user.email)
    refresh_token, _, ttl_seconds = create_refresh_token(user.id)
    _set_refresh_cookie(response, refresh_token, ttl_seconds)

    return AuthTokenResponse(
        access_token=access_token,
        user=UserReadSchema.model_validate(user),
    )


@router.post(
    "/login",
    response_model=AuthTokenResponse,
    dependencies=[Depends(RateLimiter(times=10, seconds=60))],
)
async def login_user(
    payload: LoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    normalized_email = payload.email.strip().lower()
    user = (
        await db.execute(
            select(User).where(User.email == normalized_email, User.is_active.is_(True))
        )
    ).scalar_one_or_none()

    if user is None or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    access_token = create_access_token(user.id, user.email)
    refresh_token, _, ttl_seconds = create_refresh_token(user.id)
    _set_refresh_cookie(response, refresh_token, ttl_seconds)

    return AuthTokenResponse(
        access_token=access_token,
        user=UserReadSchema.model_validate(user),
    )


@router.post(
    "/refresh",
    response_model=AuthTokenResponse,
    dependencies=[Depends(RateLimiter(times=20, seconds=60))],
)
async def refresh_access_token(
    response: Response,
    refresh_cookie: str | None = Cookie(default=None, alias=REFRESH_COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
):
    if not refresh_cookie:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing refresh token cookie",
        )

    try:
        payload = decode_jwt_token(refresh_cookie, expected_type="refresh")
        user_id = int(payload["sub"])
        old_jti = str(payload["jti"])
        exp = int(payload["exp"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        ) from exc

    if await is_refresh_jti_revoked(old_jti):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has already been revoked",
        )

    user = (
        await db.execute(select(User).where(User.id == user_id, User.is_active.is_(True)))
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account not found",
        )

    remaining_ttl = max(exp - int(datetime.now(UTC).timestamp()), 60)
    await revoke_refresh_jti(old_jti, remaining_ttl)

    access_token = create_access_token(user.id, user.email)
    new_refresh, _, ttl_seconds = create_refresh_token(user.id)
    _set_refresh_cookie(response, new_refresh, ttl_seconds)

    return AuthTokenResponse(
        access_token=access_token,
        user=UserReadSchema.model_validate(user),
    )


@router.post("/logout")
async def logout_user(
    response: Response,
    refresh_cookie: str | None = Cookie(default=None, alias=REFRESH_COOKIE_NAME),
):
    if refresh_cookie:
        try:
            payload = decode_jwt_token(refresh_cookie, expected_type="refresh")
            old_jti = str(payload["jti"])
            exp = int(payload["exp"])
            remaining_ttl = max(exp - int(datetime.now(UTC).timestamp()), 60)
            await revoke_refresh_jti(old_jti, remaining_ttl)
        except (jwt.PyJWTError, KeyError, ValueError):
            pass

    response.delete_cookie(key=REFRESH_COOKIE_NAME, path="/")
    return {"status": "logged_out"}


@router.get("/me", response_model=UserReadSchema)
async def read_current_user(current_user: User = Depends(get_current_user)):
    return UserReadSchema.model_validate(current_user)


@router.patch("/me", response_model=UserReadSchema)
async def update_current_user(
    payload: UserUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(current_user, field, value)

    await db.commit()
    await db.refresh(current_user)
    return UserReadSchema.model_validate(current_user)


@router.post("/telegram-link-code", response_model=TelegramLinkCodeResponse)
async def create_telegram_link_code(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # Remove any unconsumed old codes for this user
    await db.execute(
        delete(TelegramLinkCode).where(
            TelegramLinkCode.user_id == current_user.id,
            TelegramLinkCode.used_at.is_(None),
        )
    )

    code = generate_telegram_link_code(8)
    expires_at = datetime.now(UTC) + timedelta(minutes=10)
    link_entry = TelegramLinkCode(
        code=code,
        user_id=current_user.id,
        expires_at=expires_at,
    )
    db.add(link_entry)
    await db.commit()

    return TelegramLinkCodeResponse(
        code=code,
        expires_at=expires_at,
        bot_command=f"/link {code}",
    )


@router.delete("/telegram-link", response_model=UserReadSchema)
async def unlink_telegram_account(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    current_user.telegram_id = None
    await db.commit()
    await db.refresh(current_user)
    return UserReadSchema.model_validate(current_user)
