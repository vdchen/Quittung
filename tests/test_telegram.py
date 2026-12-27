from unittest.mock import ANY, AsyncMock, MagicMock, patch

import pytest
from aiogram import types
from fastapi import HTTPException

from app.api.endpoints.v1.telegram import (
    _get_bot,
    command_export_handler,
    command_start_handler,
    handle_webhook_document,
    handle_webhook_photo,
)
from tests.utils import get_url


def _make_mock_bot(file_path: str = "photos/file.jpg") -> AsyncMock:
    mock_bot = AsyncMock()
    mock_bot.get_file.return_value = MagicMock(file_path=file_path)
    mock_bot.session = MagicMock()
    mock_bot.session.close = AsyncMock()
    return mock_bot


@pytest.mark.asyncio
async def test_telegram_webhook_invalid_secret(client):
    """Verify that the webhook rejects requests with the wrong secret token."""
    with patch("app.api.endpoints.v1.telegram.settings") as mock_settings:
        mock_settings.TELEGRAM_WEBHOOK_SECRET = "super-secret"

        response = await client.post(
            get_url("/telegram/webhook"),
            json={"update_id": 1},
            headers={"X-Telegram-Bot-Api-Secret-Token": "wrong-secret"},
        )

        assert response.status_code == 403
        assert response.json()["detail"] == "Invalid webhook secret."


@pytest.mark.asyncio
async def test_telegram_webhook_missing_secret_returns_500(client):
    """Verify that a missing TELEGRAM_WEBHOOK_SECRET causes a 500 (misconfiguration),
    not silent acceptance of unauthenticated traffic."""
    with patch("app.api.endpoints.v1.telegram.settings") as mock_settings:
        mock_settings.TELEGRAM_WEBHOOK_SECRET = None

        response = await client.post(
            get_url("/telegram/webhook"),
            json={"update_id": 1},
            headers={"X-Telegram-Bot-Api-Secret-Token": "any-value"},
        )

        assert response.status_code == 500
        assert "misconfiguration" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_telegram_webhook_success(client):
    """Verify that a valid webhook request feeds the update and closes the bot session."""
    mock_bot = _make_mock_bot()
    with (
        patch("app.api.endpoints.v1.telegram.settings") as mock_settings,
        patch("app.api.endpoints.v1.telegram.dp.feed_update", new_callable=AsyncMock) as mock_feed,
        patch("app.api.endpoints.v1.telegram.Bot", return_value=mock_bot),
    ):
        mock_settings.TELEGRAM_WEBHOOK_SECRET = "super-secret"
        mock_settings.TELEGRAM_BOT_TOKEN = "fake:token"

        response = await client.post(
            get_url("/telegram/webhook"),
            json={"update_id": 123},
            headers={"X-Telegram-Bot-Api-Secret-Token": "super-secret"},
        )

        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
        mock_feed.assert_called_once()
        mock_bot.session.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_command_start():
    """Test the /start command handler."""
    message = AsyncMock(spec=types.Message)
    message.from_user = MagicMock()
    message.from_user.full_name = "Test User"
    message.answer = AsyncMock()

    await command_start_handler(message)

    message.answer.assert_called_once()
    args, _ = message.answer.call_args
    assert "Hi Test User!" in args[0]


@pytest.mark.asyncio
async def test_command_export():
    """Test the /export command handler triggers the celery task."""
    message = AsyncMock(spec=types.Message)
    message.chat = MagicMock()
    message.chat.id = 999
    message.answer = AsyncMock()

    with patch("app.api.endpoints.v1.telegram.generate_export_task.delay") as mock_task:
        await command_export_handler(message)

        mock_task.assert_called_once_with(ANY, 999)
        message.answer.assert_called_once_with(
            "⏳ Generating your Excel report... Please wait a moment."
        )


@pytest.mark.asyncio
async def test_handle_webhook_photo():
    """Test photo upload handler streams download, closes bot session, and queues task."""
    message = AsyncMock(spec=types.Message)
    message.chat = MagicMock()
    message.chat.id = 123
    photo_mock = MagicMock(spec=types.PhotoSize)
    photo_mock.file_id = "photo_id"
    message.photo = [photo_mock]
    message.answer = AsyncMock()

    mock_bot = _make_mock_bot("photos/file.jpg")

    with (
        patch("app.api.endpoints.v1.telegram._get_bot", return_value=mock_bot),
        patch(
            "app.api.endpoints.v1.telegram._download_telegram_file",
            new_callable=AsyncMock,
            return_value=(True, None),
        ),
        patch("app.api.endpoints.v1.telegram.process_receipt_task.delay") as mock_task,
    ):
        await handle_webhook_photo(message)

        mock_task.assert_called_once()
        mock_bot.session.close.assert_awaited_once()
        message.answer.assert_called_once_with("✅ Processing your receipt now!")


@pytest.mark.asyncio
async def test_handle_webhook_document():
    """Test document (PDF) upload handler."""
    message = AsyncMock(spec=types.Message)
    message.chat = MagicMock()
    message.chat.id = 456
    doc_mock = MagicMock(spec=types.Document)
    doc_mock.file_id = "doc_id"
    doc_mock.file_name = "receipt.pdf"
    doc_mock.mime_type = "application/pdf"
    message.document = doc_mock
    message.answer = AsyncMock()

    mock_bot = _make_mock_bot("docs/file.pdf")

    with (
        patch("app.api.endpoints.v1.telegram._get_bot", return_value=mock_bot),
        patch(
            "app.api.endpoints.v1.telegram._download_telegram_file",
            new_callable=AsyncMock,
            return_value=(True, None),
        ),
        patch("app.api.endpoints.v1.telegram.process_receipt_task.delay") as mock_task,
    ):
        await handle_webhook_document(message)

        mock_task.assert_called_once_with(ANY, "application/pdf", 456)
        mock_bot.session.close.assert_awaited_once()
        message.answer.assert_called_once_with("✅ Processing your receipt now!")


@pytest.mark.asyncio
async def test_handle_webhook_document_unsupported_mime():
    """Verify unsupported Telegram document MIME types are rejected before download."""
    message = AsyncMock(spec=types.Message)
    message.chat = MagicMock()
    message.chat.id = 456
    doc_mock = MagicMock(spec=types.Document)
    doc_mock.mime_type = "application/x-msdownload"
    message.document = doc_mock
    message.answer = AsyncMock()

    with patch("app.api.endpoints.v1.telegram.process_receipt_task.delay") as mock_task:
        await handle_webhook_document(message)

        mock_task.assert_not_called()
        message.answer.assert_called_once()
        assert "unsupported" in message.answer.call_args[0][0].lower()


@pytest.mark.asyncio
async def test_handle_webhook_document_too_large():
    """Verify oversized Telegram documents notify the user and are not queued."""
    message = AsyncMock(spec=types.Message)
    message.chat = MagicMock()
    message.chat.id = 456
    doc_mock = MagicMock(spec=types.Document)
    doc_mock.file_id = "big_doc"
    doc_mock.mime_type = "application/pdf"
    message.document = doc_mock
    message.answer = AsyncMock()

    mock_bot = _make_mock_bot("docs/big.pdf")

    with (
        patch("app.api.endpoints.v1.telegram._get_bot", return_value=mock_bot),
        patch(
            "app.api.endpoints.v1.telegram._download_telegram_file",
            new_callable=AsyncMock,
            return_value=(False, "file_too_large"),
        ),
        patch("app.api.endpoints.v1.telegram.process_receipt_task.delay") as mock_task,
    ):
        await handle_webhook_document(message)

        mock_task.assert_not_called()
        mock_bot.session.close.assert_awaited_once()
        assert "too large" in message.answer.call_args[0][0].lower()


@pytest.mark.asyncio
async def test_get_bot_missing_token():
    """Verify that _get_bot raises HTTPException when token is missing."""
    with patch("app.api.endpoints.v1.telegram.settings") as mock_settings:
        mock_settings.TELEGRAM_BOT_TOKEN = None
        with pytest.raises(HTTPException) as exc:
            _get_bot()
        assert exc.value.status_code == 503
        assert "TELEGRAM_BOT_TOKEN missing" in exc.value.detail


@pytest.mark.asyncio
async def test_download_telegram_file_streaming_and_help_handler(tmp_path):
    """Verify _download_telegram_file handles 200 OK stream, HTTP errors, and mid-stream size overflow."""
    from app.api.endpoints.v1.telegram import _download_telegram_file, command_help_handler

    # /help handler
    help_msg = AsyncMock(spec=types.Message)
    help_msg.answer = AsyncMock()
    await command_help_handler(help_msg)
    help_msg.answer.assert_called_once()
    assert "/link" in help_msg.answer.call_args[0][0]

    # Photo too large rejection
    big_photo_msg = AsyncMock(spec=types.Message)
    big_photo_msg.chat = MagicMock(id=321)
    p_mock = MagicMock(spec=types.PhotoSize, file_id="big_p")
    big_photo_msg.photo = [p_mock]
    big_photo_msg.answer = AsyncMock()
    mock_bot = _make_mock_bot("photos/big.jpg")
    with (
        patch("app.api.endpoints.v1.telegram._get_bot", return_value=mock_bot),
        patch(
            "app.api.endpoints.v1.telegram._download_telegram_file",
            new_callable=AsyncMock,
            return_value=(False, "file_too_large"),
        ),
    ):
        await handle_webhook_photo(big_photo_msg)
        assert "too large" in big_photo_msg.answer.call_args[0][0].lower()

    # Streaming download: 200 OK success, 404 failure, and size cap deletion
    class _FakeStreamResp:
        def __init__(self, status_code: int, chunks: list[bytes]):
            self.status_code = status_code
            self._chunks = chunks

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aiter_bytes(self, _chunk_size: int):
            for c in self._chunks:
                yield c

    def _patch_stream_client(mock_http, resp_obj):
        inst = MagicMock()
        inst.stream.return_value = resp_obj
        cm = AsyncMock()
        cm.__aenter__.return_value = inst
        cm.__aexit__.return_value = False
        mock_http.return_value = cm

    dest_ok = tmp_path / "dl_ok.jpg"
    with patch("app.api.endpoints.v1.telegram.httpx.AsyncClient") as mock_http:
        _patch_stream_client(mock_http, _FakeStreamResp(200, [b"hello-", b"world"]))
        ok, reason = await _download_telegram_file("https://example.org/f.jpg", str(dest_ok))
        assert ok is True and reason is None
        assert dest_ok.read_bytes() == b"hello-world"

    dest_404 = tmp_path / "dl_404.jpg"
    with patch("app.api.endpoints.v1.telegram.httpx.AsyncClient") as mock_http:
        _patch_stream_client(mock_http, _FakeStreamResp(404, []))
        ok, reason = await _download_telegram_file("https://example.org/404.jpg", str(dest_404))
        assert ok is False and reason == "download_failed"

    dest_big = tmp_path / "dl_big.jpg"
    with (
        patch("app.api.endpoints.v1.telegram.httpx.AsyncClient") as mock_http,
        patch("app.api.endpoints.v1.telegram._MAX_BYTES", 5),
    ):
        _patch_stream_client(mock_http, _FakeStreamResp(200, [b"123456789"]))
        ok, reason = await _download_telegram_file("https://example.org/big.jpg", str(dest_big))
        assert ok is False and reason == "file_too_large"
        assert not dest_big.exists()
