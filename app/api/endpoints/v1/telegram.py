import os
import secrets
import uuid

import aiofiles
import httpx
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command, CommandStart
from fastapi import APIRouter, Header, HTTPException, Request

from app.api.endpoints.v1.receipts import CONTENT_TYPE_MAP
from app.core.config import settings
from app.tasks.worker import generate_export_task, process_receipt_task

router = APIRouter(prefix="/telegram", tags=["Telegram Webhook"])

# Dispatcher is stateless and safe to create at module level.
dp = Dispatcher()

_CHUNK = 65_536  # 64 KB
_MAX_BYTES = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024


def _get_bot() -> Bot:
    """
    Lazily create the Bot instance so that a missing token raises a clear
    error at request time rather than crashing the application on startup.
    """
    if not settings.TELEGRAM_BOT_TOKEN:
        raise HTTPException(
            status_code=503,
            detail="Telegram bot is not configured (TELEGRAM_BOT_TOKEN missing).",
        )
    return Bot(token=settings.TELEGRAM_BOT_TOKEN)


async def _download_telegram_file(file_url: str, dest_path: str) -> tuple[bool, str | None]:
    """
    Stream a Telegram file to disk in 64 KB chunks with a hard MAX_UPLOAD_SIZE_MB cap.
    Returns (True, None) on success, or (False, reason) on failure/overflow.
    """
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
    """
    Endpoint for Telegram to POST updates to.

    Security: Telegram includes the secret token (set via set_webhook()) in the
    X-Telegram-Bot-Api-Secret-Token header on every request.

    Validation is ALWAYS performed in constant time. If TELEGRAM_WEBHOOK_SECRET
    is not configured the server returns 500 (misconfiguration) rather than
    silently accepting all traffic.
    """
    # --- Webhook secret validation (unconditional, constant-time) ---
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
        update = types.Update(**update_data)
        await dp.feed_update(bot=bot, update=update)
    finally:
        await bot.session.close()
    return {"status": "ok"}


@dp.message(CommandStart())
async def command_start_handler(message: types.Message):
    """Handle /start command."""
    await message.answer(
        f"Hi {message.from_user.full_name}! 👋\n\n"
        "I am Quittung Bot. Send me a photo or a PDF of your receipt, "
        "and I will help you process it!\n\n"
        "📊 *Commands*:\n"
        "• /export - Get an Excel report of all your receipts.\n"
        "• /help - Shows help message.\n\n"
    )


@dp.message(Command("help"))
async def command_help_handler(message: types.Message):
    """Handle /help command."""
    await message.answer(
        "📖 *Quittung Bot Help*\n\n"
        "You can send me:\n"
        "1. 📄 *PDF Files* - PDF receipts will be parsed.\n"
        "2. 📸 *Photos* - Image receipts will be processed using OCR.\n\n"
        "📊 *Commands*:\n"
        "• /start - Shows start message.\n"
        "• /export - Get an Excel report of all your receipts.\n"
        "• /help - Shows help message.\n\n"
        "Just upload a file or use a command!",
        parse_mode="Markdown",
    )


@dp.message(Command("export"))
async def command_export_handler(message: types.Message):
    """Handle /export command."""
    file_name = f"report_{uuid.uuid4().hex[:8]}.xlsx"
    generate_export_task.delay(file_name, message.chat.id)
    await message.answer("⏳ Generating your Excel report... Please wait a moment.")


@dp.message(F.document)
async def handle_webhook_document(message: types.Message):
    """Handle documents (e.g. PDF receipts) sent to the bot."""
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
    """Handle photo receipts sent to the bot."""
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