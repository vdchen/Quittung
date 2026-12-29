from decimal import Decimal
from unittest.mock import MagicMock, mock_open, patch

import pytest
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.models.receipt import Receipt
from app.services.ai_service import process_receipt_image
from app.services.notifications import format_receipt_error_ai_validation
from app.tasks.worker import process_receipt_task


@pytest.mark.asyncio
async def test_worker_with_malformed_ai_json(db_session):
    """
    Integration-style test: Mock the Gemini Client directly to return malformed data.
    This verifies that ai_service -> worker pipeline handles Pydantic validation errors.
    """
    file_path = "fake/receipt.jpg"
    chat_id = 111222

    with (
        patch("app.services.ai_service.genai.Client") as mock_client_class,
        patch("builtins.open", mock_open(read_data=b"fake_bytes")),
        patch("os.path.exists", return_value=True),
        patch("app.tasks.worker.send_telegram_message") as mock_tg,
        patch("app.tasks.worker.async_session_maker") as mock_session_factory,
        patch("app.tasks.worker.current_task") as mock_task,
    ):
        mock_session_factory.return_value.__aenter__.return_value = db_session
        mock_task.request.retries = 5
        mock_task.max_retries = 5

        mock_client = MagicMock()
        mock_client_class.return_value = mock_client

        mock_response = MagicMock()
        mock_response.parsed = {"merchant_name": "Broken Store"}
        mock_client.models.generate_content.return_value = mock_response

        result = await process_receipt_task(file_path, "image/jpeg", chat_id)

        assert result["status"] == "error"
        mock_tg.assert_called_with(chat_id, format_receipt_error_ai_validation())


@pytest.mark.asyncio
async def test_worker_with_valid_ai_json(db_session):
    """
    Verify the successful integration path with full German Beleg VAT & tax fields.
    """
    file_path = "fake/receipt.jpg"
    chat_id = 333444

    with (
        patch("app.services.ai_service.genai.Client") as mock_client_class,
        patch("builtins.open", mock_open(read_data=b"fake_bytes")),
        patch("os.path.exists", return_value=True),
        patch("app.tasks.worker.send_telegram_message") as mock_tg,
        patch("app.tasks.worker.async_session_maker") as mock_session_factory,
    ):
        mock_session_factory.return_value.__aenter__.return_value = db_session

        mock_client = MagicMock()
        mock_client_class.return_value = mock_client

        mock_response = MagicMock()
        mock_response.parsed = {
            "merchant_name": "Real Integration Store",
            "merchant_address": "Friedrichstr. 100, 10117 Berlin",
            "merchant_vat_id": "DE998877665",
            "receipt_number": "BON-7742",
            "document_type": "invoice",
            "payment_method": "card",
            "total_amount": 42.50,
            "total_net": 35.71,
            "total_tax": 6.79,
            "tip_amount": 0.0,
            "currency": "EUR",
            "vat_breakdown": [
                {
                    "rate": 19.0,
                    "net_amount": 35.71,
                    "tax_amount": 6.79,
                    "gross_amount": 42.50,
                }
            ],
            "items": [
                {
                    "name": "Printer Toner",
                    "price": 42.50,
                    "category": "Office Supplies",
                    "subcategory": None,
                    "vat_rate": 19.0,
                    "is_tax_deductible": True,
                    "deduction_type": "werbungskosten",
                }
            ],
        }
        mock_client.models.generate_content.return_value = mock_response

        result = await process_receipt_task(file_path, "image/jpeg", chat_id)
        await db_session.commit()

        assert result["status"] == "success"
        mock_tg.assert_called()
        args, _ = mock_tg.call_args
        assert "Real Integration Store" in args[1]
        assert "42.50" in args[1] or "42.5" in args[1]

        # Verify prompt mentions 2-level categories and German MwSt / VAT fields
        call_kwargs = mock_client.models.generate_content.call_args.kwargs
        prompt_text = call_kwargs["contents"][0].parts[0].text
        assert "Office Supplies" in prompt_text
        assert "Restaurants" in prompt_text
        assert "vat_breakdown" in prompt_text or "VAT" in prompt_text

        # Verify all German Beleg fields were persisted in PostgreSQL as exact Decimals
        saved = (
            await db_session.execute(
                select(Receipt)
                .where(Receipt.merchant_name == "Real Integration Store")
                .options(selectinload(Receipt.items))
            )
        ).scalar_one()
        assert saved.total_amount == Decimal("42.50")
        assert saved.total_tax == Decimal("6.79")
        assert saved.total_net == Decimal("35.71")
        assert saved.merchant_vat_id == "DE998877665"
        assert saved.receipt_number == "BON-7742"
        assert saved.payment_method == "card"
        assert saved.document_type == "invoice"
        assert len(saved.vat_breakdown) == 1
        assert saved.items[0].category == "Office Supplies"
        assert saved.items[0].is_tax_deductible is True
        assert saved.items[0].vat_rate == Decimal("19.00")


@pytest.mark.asyncio
async def test_ai_service_missing_api_key_raises_value_error():
    """Verify clear ValueError when GOOGLE_API_KEY is unconfigured."""
    with patch("app.services.ai_service.settings") as mock_settings:
        mock_settings.GOOGLE_API_KEY = None
        mock_settings.SUPPORTED_MIME_TYPES = ["image/jpeg"]
        with pytest.raises(ValueError, match="GOOGLE_API_KEY is not configured"):
            await process_receipt_image(b"fake_bytes", "image/jpeg")
