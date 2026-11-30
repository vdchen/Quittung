import os
from datetime import datetime

import pytest

from app.models.receipt import LineItem, Receipt
from app.schemas.receipt import LineItemSchema, ReceiptExtractionSchema
from app.services.export_service import generate_expenses_report
from app.services.notifications import format_receipt_error_generic
from app.services.receipt_service import is_duplicate, save_extracted_receipt


@pytest.fixture
def mock_extraction():
    """Returns a fake AI extraction object."""
    return ReceiptExtractionSchema(
        merchant_name="Unique Service Store",
        total_amount=50.0,
        currency="EUR",
        date=datetime(2026, 1, 1),
        items=[
            LineItemSchema(name="Item 1", price=20.0, category="Food"),
            LineItemSchema(name="Item 2", price=30.0, category="Drinks"),
        ],
    )


@pytest.mark.asyncio
async def test_save_extracted_receipt_success(db_session, mock_extraction):
    receipt = await save_extracted_receipt(
        db=db_session,
        extraction=mock_extraction,
        telegram_id=12345,
    )

    assert receipt.id is not None
    assert receipt.merchant_name == "Unique Service Store"
    assert len(receipt.items) == 2
    assert receipt.items[0].name == "Item 1"


@pytest.mark.asyncio
async def test_duplicate_detection(db_session, mock_extraction):
    await save_extracted_receipt(db_session, mock_extraction, telegram_id=12345)

    duplicate = await is_duplicate(db_session, 12345, mock_extraction)
    assert duplicate is True


@pytest.mark.asyncio
async def test_duplicate_detection_skips_when_date_missing(db_session):
    """When extraction.date is None, is_duplicate returns False cleanly without NULL equality bugs."""
    extraction = ReceiptExtractionSchema(
        merchant_name="Undated Store",
        total_amount=12.50,
        currency="EUR",
        date=None,
        items=[LineItemSchema(name="Coffee", price=12.50, category="Drinks")],
    )
    assert await is_duplicate(db_session, 12345, extraction) is False


def test_format_receipt_error_generic_escapes_html():
    """Verify untrusted exception strings are HTML-escaped for Telegram."""
    formatted = format_receipt_error_generic("<script>alert('x')</script> & error")
    assert "&lt;script&gt;" in formatted
    assert "&amp;" in formatted
    assert "<script>" not in formatted


@pytest.mark.asyncio
async def test_generate_expenses_report_creation(db_session):
    """Tests the actual creation of an Excel file by the service."""
    new_receipt = Receipt(
        telegram_id=12345,
        merchant_name="Export Test Shop",
        total_amount=50.0,
        currency="EUR",
        date=datetime(2026, 1, 1),
    )
    db_session.add(new_receipt)
    await db_session.flush()

    item = LineItem(receipt_id=new_receipt.id, name="Test Item", price=50.0, category="Other")
    db_session.add(item)
    await db_session.commit()

    file_name = "test_export.xlsx"
    output_path = await generate_expenses_report(db_session, telegram_id=12345, file_name=file_name)

    assert output_path is not None
    assert os.path.exists(output_path)
    assert output_path.endswith(".xlsx")

    if os.path.exists(output_path):
        os.remove(output_path)