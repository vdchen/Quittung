import os
from datetime import datetime
from decimal import Decimal

import openpyxl
import pytest

from app.core.security import hash_password
from app.models.receipt import LineItem, Receipt
from app.models.user import User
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
async def test_generate_expenses_report_includes_tax_summary_and_two_level_categories(
    db_session,
):
    """Verify upgraded Excel workbook contains Tax Summary sheet, Subcategory, Tax Bucket, and supports user_id."""
    user = User(
        email="exporter@example.de",
        hashed_password=hash_password("ExportPassword2026!"),
        full_name="Exporter",
        telegram_id=12345,
        tax_profile="employee",
    )
    db_session.add(user)
    await db_session.flush()

    new_receipt = Receipt(
        user_id=user.id,
        telegram_id=12345,
        merchant_name="Export Test Shop",
        payment_method="card",
        total_amount=Decimal("150.00"),
        total_net=Decimal("126.05"),
        total_tax=Decimal("23.95"),
        vat_breakdown=[{"rate": "19.00", "net_amount": "126.05", "tax_amount": "23.95", "gross_amount": "150.00"}],
        currency="EUR",
        date=datetime(2026, 1, 15),
    )
    db_session.add(new_receipt)
    await db_session.flush()

    db_session.add_all(
        [
            LineItem(
                receipt_id=new_receipt.id,
                name="Bio Milch",
                price=Decimal("30.00"),
                category="Groceries",
                subcategory="Dairy",
                vat_rate=Decimal("7.00"),
                is_tax_deductible=False,
                deduction_type="none",
            ),
            LineItem(
                receipt_id=new_receipt.id,
                name="USB Headset",
                price=Decimal("120.00"),
                category="Work Equipment",
                vat_rate=Decimal("19.00"),
                is_tax_deductible=True,
                deduction_type="werbungskosten",
            ),
        ]
    )
    await db_session.commit()

    file_name = "test_export_v2.xlsx"
    output_path = await generate_expenses_report(
        db_session,
        telegram_id=None,
        file_name=file_name,
        user_id=user.id,
    )

    assert output_path is not None
    assert os.path.exists(output_path)
    assert output_path.endswith(".xlsx")

    wb = openpyxl.load_workbook(output_path)
    assert "All Items" in wb.sheetnames
    assert "Global Analytics" in wb.sheetnames
    assert "Tax Summary" in wb.sheetnames

    headers = [cell.value for cell in wb["All Items"][1]]
    assert "Subcategory" in headers
    assert "Tax Bucket" in headers
    assert "VAT Rate (%)" in headers
    wb.close()

    if os.path.exists(output_path):
        os.remove(output_path)