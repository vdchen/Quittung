from datetime import datetime
from unittest.mock import AsyncMock, mock_open, patch

import httpx
import pytest

from app.models.receipt import Receipt
from app.schemas.receipt import LineItemSchema, ReceiptExtractionSchema
from app.services.notifications import (
    format_receipt_duplicate,
    format_receipt_error_ai_unavailable,
)
from app.tasks.worker import generate_export_task, process_receipt_task, send_telegram_message


@pytest.fixture
def mock_extraction_result():
    fixed_date = datetime(2026, 3, 9, 12, 0, 0)
    return ReceiptExtractionSchema(
        merchant_name="Unique Worker Store",
        total_amount=100.0,
        currency="EUR",
        date=fixed_date,
        items=[LineItemSchema(name="Test Item", price=100.0, category="Test")]
    )

@pytest.mark.asyncio
async def test_process_receipt_task_success(db_session, mock_extraction_result):
    """
    Tests the full worker flow: File read -> AI Mock -> DB Save -> Telegram Mock.
    """
    file_path = "fake/path/receipt.jpg"
    chat_id = 99999
    
    # We must patch multiple things to isolate the worker
    with patch("builtins.open", mock_open(read_data=b"fake_bytes")), \
         patch("os.path.exists", return_value=True), \
         patch("app.tasks.worker.process_receipt_image") as mock_ai, \
         patch("app.tasks.worker.send_telegram_message") as mock_tg, \
         patch("app.tasks.worker.async_session_maker") as mock_session_factory:
        
        # 1. Setup Mocks
        mock_ai.return_value = mock_extraction_result
        # The worker creates its own session, so we make it use our test session
        mock_session_factory.return_value.__aenter__.return_value = db_session
        
        # 2. Execute Task
        # Note: We call the function directly, bypassing Celery's queue
        result = await process_receipt_task(file_path, "image/jpeg", chat_id)

        # Force the session to commit to the test database
        await db_session.commit()
        
        # 3. Clinical Assertions
        assert result["status"] == "success"
        
        # Verify DB entry was created
        receipt = (await db_session.execute(
            Receipt.__table__.select().where(Receipt.merchant_name == "Unique Worker Store")
        )).first()
        assert receipt is not None
        
        # Verify Telegram was called with success message
        mock_tg.assert_called_once()
        args, _ = mock_tg.call_args
        assert "✅ <b>Receipt Processed</b>" in args[1]

@pytest.mark.asyncio
async def test_process_receipt_task_duplicate(db_session, mock_extraction_result):
    file_path = "fake/path/receipt.jpg"
    chat_id = 88888

    with patch("builtins.open", mock_open(read_data=b"fake_bytes")), \
         patch("os.path.exists", return_value=True), \
         patch("app.tasks.worker.process_receipt_image") as mock_ai, \
         patch("app.tasks.worker.send_telegram_message") as mock_tg, \
         patch("app.tasks.worker.async_session_maker") as mock_session_factory:

        mock_ai.return_value = mock_extraction_result
        mock_session_factory.return_value.__aenter__.return_value = db_session

        # First run
        await process_receipt_task(file_path, "image/jpeg", chat_id)
        
        # Ensure session is clear and data is persisted
        await db_session.commit()
        db_session.expire_all() 

        # Second run
        result = await process_receipt_task(file_path, "image/jpeg", chat_id)

        assert result["status"] == "duplicate"
        mock_tg.assert_called_with(chat_id, format_receipt_duplicate())

@pytest.mark.asyncio
async def test_generate_export_task_success(db_session):
    chat_id = 285745690
    file_name = "test_report.xlsx"
    dummy_path = "uploads/test_report.xlsx"

    # Patch 'settings' inside app.tasks.worker
    with patch("app.tasks.worker.async_session_maker") as mock_session_factory, \
         patch("app.tasks.worker.settings") as mock_settings, \
         patch("app.tasks.worker.generate_expenses_report") as mock_gen, \
         patch("app.tasks.worker.send_telegram_document", new_callable=AsyncMock) as mock_tg_doc:

        # Configure the mock settings
        mock_settings.TELEGRAM_BOT_TOKEN = "fake-token"
        
        mock_session_factory.return_value.__aenter__.return_value = db_session
        mock_gen.return_value = dummy_path

        result = await generate_export_task(file_name, chat_id)

        assert result["status"] == "completed"
        mock_tg_doc.assert_called_once()

@pytest.mark.asyncio
async def test_process_receipt_task_failure_notifies_telegram(db_session):
    with patch("builtins.open", mock_open(read_data=b"fake")), \
         patch("os.path.exists", return_value=True), \
         patch("app.tasks.worker.process_receipt_image", side_effect=Exception("AI Service Down")), \
         patch("app.tasks.worker.send_telegram_message") as mock_tg, \
         patch("app.tasks.worker.current_task") as mock_task:
        
        # Simulate that we are on the LAST retry (Attempt 5/5)
        mock_task.request.retries = 5
        mock_task.max_retries = 5
        
        # Execute the task
        result = await process_receipt_task("fake.jpg", "image/jpeg", chat_id=123)
        
        assert result["status"] == "error"
        # Verify the error message was sent to the user
        mock_tg.assert_called_with(
            123,
            format_receipt_error_ai_unavailable()
        )

@pytest.mark.asyncio
async def test_send_telegram_message_network_error():
    """Verify that network errors during Telegram sends are logged."""
    with patch("app.tasks.worker.settings") as mock_settings:
        mock_settings.TELEGRAM_BOT_TOKEN = "fake-token"

        with patch("app.tasks.worker.httpx.AsyncClient") as mock_client_class:
            mock_instance = mock_client_class.return_value.__aenter__.return_value
            mock_instance.post = AsyncMock(side_effect=httpx.RequestError("Connection Refused"))

            with patch("app.tasks.worker.logger") as mock_log:
                await send_telegram_message(12345, "Test message")

                mock_log.error.assert_called()
                call_kwargs = mock_log.error.call_args
                event_name = call_kwargs[0][0] if call_kwargs[0] else call_kwargs[1].get("event", "")
                assert "telegram" in event_name.lower() or "request" in event_name.lower()


@pytest.mark.asyncio
async def test_export_task_empty_and_failure_and_document_upload(db_session, tmp_path):
    """Verify empty export notifies user, failed export notifies after max retries, and send_telegram_document uploads file."""
    from app.services.notifications import format_export_empty, format_export_error
    from app.tasks.worker import send_telegram_document

    # 1. Empty export notifies user with format_export_empty
    with (
        patch("app.tasks.worker.async_session_maker") as mock_session_factory,
        patch("app.tasks.worker.generate_expenses_report", new_callable=AsyncMock, return_value=None),
        patch("app.tasks.worker.send_telegram_message", new_callable=AsyncMock) as mock_msg,
    ):
        mock_session_factory.return_value.__aenter__.return_value = db_session
        res = await generate_export_task("empty.xlsx", chat_id=4040)
        assert res["status"] == "completed"
        mock_msg.assert_awaited_once_with(chat_id=4040, text=format_export_empty())

    # 2. Export failure after max retries notifies user with format_export_error
    with (
        patch("app.tasks.worker.async_session_maker", side_effect=RuntimeError("Disk full")),
        patch("app.tasks.worker.send_telegram_message", new_callable=AsyncMock) as mock_msg,
        patch("app.tasks.worker.current_task") as mock_task,
    ):
        mock_task.request.retries = 3
        mock_task.max_retries = 3
        res = await generate_export_task("err.xlsx", chat_id=4040)
        assert res["status"] == "error"
        mock_msg.assert_awaited_once_with(4040, format_export_error())

    # 3. send_telegram_document multipart POST
    doc_file = tmp_path / "report.xlsx"
    doc_file.write_bytes(b"xlsx-bytes")
    with (
        patch("app.tasks.worker.settings") as mock_settings,
        patch("app.tasks.worker.httpx.AsyncClient") as mock_client_class,
    ):
        mock_settings.TELEGRAM_BOT_TOKEN = "fake-token"
        mock_inst = mock_client_class.return_value.__aenter__.return_value
        mock_resp = AsyncMock()
        mock_resp.raise_for_status = lambda: None
        mock_inst.post = AsyncMock(return_value=mock_resp)
        await send_telegram_document(12345, str(doc_file), caption="Report")
        mock_inst.post.assert_awaited_once()
