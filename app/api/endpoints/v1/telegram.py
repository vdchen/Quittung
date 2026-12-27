import os
import secrets
import uuid
from datetime import UTC, datetime

import aiofiles
import httpx
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command, CommandStart
from fastapi import APIRouter, Header, HTTPException, Request
from sqlalchemy import select, update

from app.api.endpoints.v1.receipts import CONTENT_TYPE_MAP
from app.core.config import settings
from app.models.receipt import Receipt
from app.models.user import TelegramLinkCode, User
from app.tasks.worker import async_session_maker, generate_export_task, process_receipt_task

router = APIRouter(prefix="/telegram", tags=["Telegram Webhook"])

dp = Dispatcher()

_CHUNK = 65_536  # 64 KB
_MAX_BYTES = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024


def _get_bot() -> Bot:
    if not settings.TELEGRAM_BOT_TOKEN:
        raise HTTPException(
            status_code=503,
            detail="Telegram bot is not configured (TELEGRAM_BOT_TOKEN missing).",
        )
    return Bot(token=settings.TELEGRAM_BOT_TOKEN)


async def _download_telegram_file(file_url: str, dest_path: str) -> tuple[bool, str | None]:
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    total_bytes = 0
    try:
        async with (
            httpx.AsyncClient(timeout=30.0) as client,
            client.stream("GET", file_url) as resp,
        ):
            if resp.status_code != 200:
                return False, "download_failed"
            async with aiofiles.open(dest_path, "wb") as f:
                async for chunk in resp.aiter_bytes(_CHUNK):
                    total_bytes += len(chunk)
                    if total_bytes > _MAX_BYTES:
                        if os.path.exists(dest_path):
                            os.remove(dest_path)
                        return False, "file_too_large"
                    await f.write(chunk)
        return True, None
    except Exception:
        if os.path.exists(dest_path):
            os.remove(dest_path)
        raise


@router.post("/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: str | None = Header(None),
):
    if not settings.TELEGRAM_WEBHOOK_SECRET:
        raise HTTPException(
            status_code=500,
            detail="Server misconfiguration: TELEGRAM_WEBHOOK_SECRET is not set.",
        )
    if not x_telegram_bot_api_secret_token or not secrets.compare_digest(
        x_telegram_bot_api_secret_token, settings.TELEGRAM_WEBHOOK_SECRET
    ):
        raise HTTPException(status_code=403, detail="Invalid webhook secret.")

    bot = _get_bot()
    try:
        update_data = await request.json()
        update_obj = types.Update(**update_data)
        await dp.feed_update(bot=bot, update=update_obj)
    finally:
        await bot.session.close()
    return {"status": "ok"}


@dp.message(CommandStart())
async def command_start_handler(message: types.Message):
    await message.answer(
        f"Hi {message.from_user.full_name}! 👋\n\n"
        "I am Quittung Bot. Send me a photo or a PDF of your receipt, "
        "and I will help you process it!\n\n"
        "📊 *Commands*:\n"
        "• /export - Get an Excel report of all your receipts.\n"
        "• /link <CODE> - Link your Telegram receipts to your Web Personal Cabinet.\n"
        "• /help - Shows help message.\n\n"
    )


@dp.message(Command("help"))
async def command_help_handler(message: types.Message):
    await message.answer(
        "📖 *Quittung Bot Help*\n\n"
        "You can send me:\n"
        "1. 📄 *PDF Files* - PDF receipts & invoices will be parsed.\n"
        "2. 📸 *Photos* - Image receipts will be processed using AI OCR.\n\n"
        "📊 *Commands*:\n"
        "• /start - Shows start message.\n"
        "• /export - Get an Excel report of all your receipts.\n"
        "• /link <CODE> - Link your Telegram account to your Web Personal Cabinet.\n"
        "• /help - Shows help message.\n\n"
        "Just upload a file or use a command!",
        parse_mode="Markdown",
    )


@dp.message(Command("export"))
async def command_export_handler(message: types.Message):
    file_name = f"report_{uuid.uuid4().hex[:8]}.xlsx"
    generate_export_task.delay(file_name, message.chat.id)
    await message.answer("⏳ Generating your Excel report... Please wait a moment.")


@dp.message(Command("link"))
async def command_link_handler(message: types.Message):
    """
    Handle `/link <CODE>`: links message.chat.id to the web User account and
    merges all historical receipts uploaded from this Telegram account.
    """
    raw_text = (message.text or "").strip()
    parts = raw_text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await message.answer(
            "🔗 Usage: `/link <CODE>`\n"
            "Generate a one-time linking code in your Quittung Web Personal Cabinet under Settings."
        )
        return

    code = parts[1].strip().upper()
    chat_id = message.chat.id
    now = datetime.now(UTC)

    async with async_session_maker() as db:
        link_row = (
            await db.execute(
                select(TelegramLinkCode).where(
                    TelegramLinkCode.code == code,
                    TelegramLinkCode.used_at.is_(None),
                    TelegramLinkCode.expires_at > now,
                )
            )
        ).scalar_one_or_none()

        if link_row is None:
            await message.answer(
                "❌ Invalid or expired link code. Please generate a new code in your Web Cabinet Settings."
            )
            return

        # Ensure this Telegram account is not already bound to another web user
        existing_tg_owner = (
            await db.execute(
                select(User).where(
                    User.telegram_id == chat_id,
                    User.id != link_row.user_id,
                )
            )
        ).scalar_one_or_none()
        if existing_tg_owner is not None:
            await message.answer(
                "⚠️ This Telegram account is already linked to another Quittung account. "
                "Please unlink it in that account's Settings first."
            )
            return

        user = (
            await db.execute(select(User).where(User.id == link_row.user_id))
        ).scalar_one()

        user.telegram_id = chat_id
        link_row.used_at = now

        # Merge historical unowned receipts from this Telegram chat_id
        merge_result = await db.execute(
            update(Receipt)
            .where(Receipt.telegram_id == chat_id, Receipt.user_id.is_(None))
            .values(user_id=user.id)
        )
        merged_count = merge_result.rowcount or 0
        await db.commit()

    await message.answer(
        f"✅ Account successfully linked to {user.email}! "
        f"Synced {merged_count} historical receipt(s) into your Web Personal Cabinet."
    )


@dp.message(F.document)
async def handle_webhook_document(message: types.Message):
    doc = message.document
    mime_type = doc.mime_type or ""
    if mime_type not in CONTENT_TYPE_MAP or mime_type not in settings.SUPPORTED_MIME_TYPES:
        await message.answer(
            "⚠️ Unsupported file type. Please send a PDF or image receipt (JPEG, PNG, WebP, HEIC)."
        )
        return

    bot = _get_bot()
    try:
        file_info = await bot.get_file(doc.file_id)
    finally:
        await bot.session.close()

    file_url = (
        f"https://api.telegram.org/file/bot{settings.TELEGRAM_BOT_TOKEN}"
        f"/{file_info.file_path}"
    )

    ext = CONTENT_TYPE_MAP[mime_type]
    unique_filename = f"{uuid.uuid4()}.{ext}"
    file_path = os.path.join(settings.UPLOAD_DIR, unique_filename)

    ok, reason = await _download_telegram_file(file_url, file_path)
    if not ok:
        if reason == "file_too_large":
            await message.answer(
                f"❌ File too large. Maximum allowed size is {settings.MAX_UPLOAD_SIZE_MB} MB."
            )
        return

    process_receipt_task.delay(file_path, mime_type, message.chat.id)
    await message.answer("✅ Processing your receipt now!")


@dp.message(F.photo)
async def handle_webhook_photo(message: types.Message):
    photo = message.photo[-1]
    bot = _get_bot()
    try:
        file_info = await bot.get_file(photo.file_id)
    finally:
        await bot.session.close()

    file_url = (
        f"https://api.telegram.org/file/bot{settings.TELEGRAM_BOT_TOKEN}"
        f"/{file_info.file_path}"
    )

    unique_filename = f"{uuid.uuid4()}.jpg"
    file_path = os.path.join(settings.UPLOAD_DIR, unique_filename)

    ok, reason = await _download_telegram_file(file_url, file_path)
    if not ok:
        if reason == "file_too_large":
            await message.answer(
                f"❌ File too large. Maximum allowed size is {settings.MAX_UPLOAD_SIZE_MB} MB."
            )
        return

    process_receipt_task.delay(file_path, "image/jpeg", message.chat.id)
    await message.answer("✅ Processing your receipt now!")