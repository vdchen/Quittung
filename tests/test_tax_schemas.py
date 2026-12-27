from datetime import datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.schemas.categories import (
    DeductionType,
    DocumentType,
    GrocerySubcategory,
    PaymentMethod,
    TopLevelCategory,
)
from app.schemas.receipt import (
    LineItemSchema,
    ReceiptExtractionSchema,
    VatBreakdownItemSchema,
)


def test_legacy_grocery_category_normalizes_to_two_level_taxonomy():
    """Legacy supermarket categories (e.g. Dairy, Deposit) map to Groceries + subcategory."""
    dairy = LineItemSchema(name="BIO VOLLMILCH", price="1.65", category="Dairy", vat_rate="7")
    assert dairy.category == TopLevelCategory.GROCERIES
    assert dairy.subcategory == GrocerySubcategory.DAIRY.value
    assert dairy.price == Decimal("1.65")
    assert dairy.vat_rate == Decimal("7.00")
    assert dairy.is_tax_deductible is False
    assert dairy.deduction_type == DeductionType.NONE

    pfand = LineItemSchema(name="PFAND 0,25", price=0.25, category="Deposit")
    assert pfand.category == TopLevelCategory.GROCERIES
    assert pfand.subcategory == GrocerySubcategory.DEPOSIT.value
    assert pfand.is_tax_deductible is False


def test_work_and_handwerker_categories_infer_tax_deductibility_defaults():
    """Deductible work/service categories infer smart tax defaults unless explicitly overridden."""
    office = LineItemSchema(name="Copy Paper A4", price="6.99", category="Office Supplies", vat_rate=19)
    assert office.category == TopLevelCategory.OFFICE_SUPPLIES
    assert office.is_tax_deductible is True
    assert office.deduction_type == DeductionType.WERBUNGSKOSTEN

    laptop = LineItemSchema(name="USB-C Dock", price="189.00", category="Work Equipment")
    assert laptop.is_tax_deductible is True
    assert laptop.deduction_type == DeductionType.WERBUNGSKOSTEN

    plumber = LineItemSchema(name="Rohrreinigung Arbeitskosten", price="140.00", category="Handwerker")
    assert plumber.is_tax_deductible is True
    assert plumber.deduction_type == DeductionType.HANDWERKER_20

    # Explicit user override to non-deductible clears deduction_type to NONE
    personal_paper = LineItemSchema(
        name="Gift Wrapping Paper",
        price="3.50",
        category="Office Supplies",
        is_tax_deductible=False,
    )
    assert personal_paper.is_tax_deductible is False
    assert personal_paper.deduction_type == DeductionType.NONE


def test_restaurant_personal_vs_bewirtung_deductibility():
    """Restaurants default to non-deductible personal dining, but support 70% Bewirtung."""
    personal_dinner = LineItemSchema(name="Pizza Margherita", price="14.50", category="Restaurants")
    assert personal_dinner.is_tax_deductible is False
    assert personal_dinner.deduction_type == DeductionType.NONE

    business_lunch = LineItemSchema(
        name="Business Lunch Menu",
        price="68.00",
        category="Restaurants",
        is_tax_deductible=True,
    )
    assert business_lunch.is_tax_deductible is True
    assert business_lunch.deduction_type == DeductionType.BEWIRTUNG_70

    explicit_bewirtung = LineItemSchema(
        name="Client Espresso",
        price="7.20",
        category="Restaurants",
        deduction_type=DeductionType.BEWIRTUNG_70,
    )
    assert explicit_bewirtung.is_tax_deductible is True
    assert explicit_bewirtung.deduction_type == DeductionType.BEWIRTUNG_70


def test_full_german_beleg_extraction_schema_and_vat_derivation():
    """Full German Beleg fields validate as exact Decimals and auto-derive total_net/total_tax."""
    receipt = ReceiptExtractionSchema(
        merchant_name="Staples Deutschland GmbH",
        merchant_address="Alexanderplatz 1, 10178 Berlin",
        merchant_vat_id="DE123456789",
        receipt_number="RE-2026-00981",
        document_type=DocumentType.INVOICE,
        payment_method=PaymentMethod.CARD,
        total_amount="125.95",
        tip_amount="0.00",
        currency="EUR",
        date=datetime(2026, 5, 14, 10, 30),
        vat_breakdown=[
            VatBreakdownItemSchema(
                rate="19.00",
                net_amount="100.00",
                tax_amount="19.00",
                gross_amount="119.00",
            ),
            VatBreakdownItemSchema(
                rate="7.00",
                net_amount="6.50",
                tax_amount="0.45",
                gross_amount="6.95",
            ),
        ],
        items=[
            LineItemSchema(
                name="Ergonomic Mouse",
                price="119.00",
                category="Work Equipment",
                vat_rate="19",
            ),
            LineItemSchema(
                name="Fachbuch Steuerrecht",
                price="6.95",
                category="Education",
                vat_rate="7",
            ),
        ],
    )

    assert receipt.total_amount == Decimal("125.95")
    # Derived automatically from vat_breakdown when omitted
    assert receipt.total_net == Decimal("106.50")
    assert receipt.total_tax == Decimal("19.45")
    assert receipt.merchant_vat_id == "DE123456789"
    assert receipt.payment_method == PaymentMethod.CARD
    assert receipt.document_type == DocumentType.INVOICE
    assert receipt.items[1].deduction_type == DeductionType.EDUCATION


def test_monetary_quantization_and_validation_guards():
    """Verify ROUND_HALF_UP quantization and rejection of invalid VAT rates or negative totals."""
    item = LineItemSchema(name="Rounded Item", price=10.555, category="Other", vat_rate=19)
    assert item.price == Decimal("10.56")

    with pytest.raises(ValidationError):
        LineItemSchema(name="Invalid VAT", price="10.00", category="Other", vat_rate="150")

    with pytest.raises(ValidationError):
        LineItemSchema(name="Negative VAT", price="10.00", category="Other", vat_rate="-7")

    with pytest.raises(ValidationError):
        ReceiptExtractionSchema(
            merchant_name="Bad Total",
            total_amount="-5.00",
            currency="EUR",
            items=[],
        )

    with pytest.raises(ValidationError):
        LineItemSchema(name="Empty Cat", price="5.00", category="   ")
