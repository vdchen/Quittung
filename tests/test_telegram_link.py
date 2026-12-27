from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram import types
from sqlalchemy import select

from app.models.receipt import Receipt
from tests.utils import get_url


@pytest.mark.asyncio
async def test_telegram_link_merges_historical_receipts_and_supports_unlink(
    client, db_session
):
    """
    Seamless linking flow:
    1. Telegram user already has 2 historical receipts saved under telegram_id=777888.
    2. User registers on the web and generates a /link <CODE>.
    3. User sends `/link <CODE>` in Telegram -> user.telegram_id is linked AND both
       historical receipts get user_id assigned so they appear in the Web Cabinet.
    4. Unlinking clears user.telegram_id while preserving already-merged receipts.
    """
    from app.api.endpoints.v1.telegram import command_link_handler

    tg_id = 777888
    r1 = Receipt(
        telegram_id=tg_id,
        merchant_name="REWE Historical 1",
        total_amount=Decimal("24.90"),
        currency="EUR",
        date=datetime(2026, 2, 10, tzinfo=UTC),
    )
    r2 = Receipt(
        telegram_id=tg_id,
        merchant_name="MediaMarkt Historical 2",
        total_amount=Decimal("199.00"),
        currency="EUR",
        date=datetime(2026, 2, 15, tzinfo=UTC),
    )
    db_session.add_all([r1, r2])
    await db_session.commit()

    # Register web user
    reg = await client.post(
        get_url("/auth/register"),
        json={
            "email": "linker@example.de",
            "password": "LinkPassword2026!",
            "full_name": "Telegram Linker",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    user_id = reg.json()["user"]["id"]
    headers = {"Authorization": f"Bearer {token}"}

    # Generate one-time link code
    code_resp = await client.post(get_url("/auth/telegram-link-code"), headers=headers)
    assert code_resp.status_code == 200
    code = code_resp.json()["code"]
    assert len(code) >= 6
    assert code_resp.json()["bot_command"] == f"/link {code}"

    # Simulate Telegram `/link <CODE>` message
    message = AsyncMock(spec=types.Message)
    message.chat = MagicMock()
    message.chat.id = tg_id
    message.text = f"/link {code}"
    message.answer = AsyncMock()

    with patch("app.api.endpoints.v1.telegram.async_session_maker") as mock_session_factory:
        mock_session_factory.return_value.__aenter__.return_value = db_session
        await command_link_handler(message)

    message.answer.assert_called_once()
    reply_text = message.answer.call_args[0][0]
    assert "linked" in reply_text.lower()
    assert "2" in reply_text

    # Re-using the same code must be rejected
    message.answer.reset_mock()
    with patch("app.api.endpoints.v1.telegram.async_session_maker") as mock_session_factory:
        mock_session_factory.return_value.__aenter__.return_value = db_session
        await command_link_handler(message)
    assert "invalid" in message.answer.call_args[0][0].lower() or "expired" in message.answer.call_args[0][0].lower()

    # Verify /auth/me shows linked telegram_id
    me_resp = await client.get(get_url("/auth/me"), headers=headers)
    assert me_resp.json()["telegram_id"] == tg_id

    # Verify historical receipts now belong to user_id
    merged = (
        await db_session.execute(select(Receipt).where(Receipt.user_id == user_id))
    ).scalars().all()
    assert len(merged) == 2

    # Unlink Telegram account
    unlink_resp = await client.delete(get_url("/auth/telegram-link"), headers=headers)
    assert unlink_resp.status_code == 200
    assert unlink_resp.json()["telegram_id"] is None


@pytest.mark.asyncio
async def test_telegram_link_rejects_missing_or_expired_code(client, db_session):
    """Verify /link without args or with an expired code notifies the user cleanly."""
    from app.api.endpoints.v1.telegram import command_link_handler
    from app.models.user import TelegramLinkCode

    reg = await client.post(
        get_url("/auth/register"),
        json={
            "email": "expired@example.de",
            "password": "ExpiredPassword2026!",
            "full_name": "Expired User",
        },
    )
    user_id = reg.json()["user"]["id"]

    expired_code = TelegramLinkCode(
        code="EXPIRED1",
        user_id=user_id,
        expires_at=datetime.now(UTC) - timedelta(minutes=5),
    )
    db_session.add(expired_code)
    await db_session.commit()

    # Missing argument
    msg_no_arg = AsyncMock(spec=types.Message)
    msg_no_arg.chat = MagicMock(id=555111)
    msg_no_arg.text = "/link"
    msg_no_arg.answer = AsyncMock()
    await command_link_handler(msg_no_arg)
    assert "/link" in msg_no_arg.answer.call_args[0][0]

    # Expired code
    msg_expired = AsyncMock(spec=types.Message)
    msg_expired.chat = MagicMock(id=555111)
    msg_expired.text = "/link EXPIRED1"
    msg_expired.answer = AsyncMock()
    with patch("app.api.endpoints.v1.telegram.async_session_maker") as mock_session_factory:
        mock_session_factory.return_value.__aenter__.return_value = db_session
        await command_link_handler(msg_expired)
    assert "invalid" in msg_expired.answer.call_args[0][0].lower() or "expired" in msg_expired.answer.call_args[0][0].lower()
