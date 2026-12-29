from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.models.receipt import LineItem, Receipt
from app.services.tax_service import (
    calculate_tax_report,
    compute_german_estg_32a_tax,
)


def test_german_estg_32a_progressive_brackets():
    """Verify § 32a EStG statutory zones: Grundfreibetrag (0%), progressive zones, 42%, and 45%."""
    # Below Grundfreibetrag (€12,096 / €12,348) -> €0 income tax
    assert compute_german_estg_32a_tax(Decimal("0.00")) == Decimal("0.00")
    assert compute_german_estg_32a_tax(Decimal("12000.00")) == Decimal("0.00")

    # Mid-income progressive tax is strictly increasing
    tax_35k = compute_german_estg_32a_tax(Decimal("35000.00"))
    tax_65k = compute_german_estg_32a_tax(Decimal("65000.00"))
    tax_120k = compute_german_estg_32a_tax(Decimal("120000.00"))
    tax_350k = compute_german_estg_32a_tax(Decimal("350000.00"))

    assert Decimal("4000.00") < tax_35k < Decimal("8000.00")
    assert tax_35k < tax_65k < tax_120k < tax_350k

    # In the 42% bracket (e.g. €100,000 -> €101,000), €1,000 extra income adds €420 tax
    diff_42 = compute_german_estg_32a_tax(Decimal("101000.00")) - compute_german_estg_32a_tax(
        Decimal("100000.00")
    )
    assert diff_42 == Decimal("420.00")

    # In the 45% Reichensteuer bracket (e.g. €300,000 -> €301,000), €1,000 adds €450 tax
    diff_45 = compute_german_estg_32a_tax(Decimal("301000.00")) - compute_german_estg_32a_tax(
        Decimal("300000.00")
    )
    assert diff_45 == Decimal("450.00")


@pytest.mark.asyncio
async def test_employee_tax_report_pauschbetrag_bewirtung_handwerker_and_gwg(db_session):
    """
    Comprehensive German Employee tax scenario:
    - €53.50 groceries (7% VAT = €3.50) -> counted in Paid MwSt, €0 deductible
    - €1,190.00 laptop (19% VAT = €190.00, net €1,000.00) -> 100% Werbungskosten + GWG >€800 net hint
    - €500.00 office desk (19% VAT) -> 100% Werbungskosten
    - €100.00 business lunch (Bewirtung 70%) -> €70.00 deductible, €30.00 non-deductible
    - €200.00 Handwerker paid by CARD -> 20% direct tax credit = €40.00
    - €150.00 Handwerker paid in CASH -> €0 credit + cash-ineligible warning (§ 35a EStG)
    - $100.00 USD receipt -> excluded from EUR tax math and reported separately
    """
    # 1. Groceries (non-deductible, 7% VAT)
    r_groc = Receipt(
        telegram_id=501,
        merchant_name="REWE",
        payment_method="card",
        total_amount=Decimal("53.50"),
        total_net=Decimal("50.00"),
        total_tax=Decimal("3.50"),
        vat_breakdown=[{"rate": "7.00", "net_amount": "50.00", "tax_amount": "3.50", "gross_amount": "53.50"}],
        currency="EUR",
        date=datetime(2026, 3, 10, tzinfo=UTC),
    )
    # 2. Laptop (€1,190 gross / €1,000 net -> triggers GWG hint) + Desk (€500 gross)
    r_work = Receipt(
        telegram_id=501,
        merchant_name="Cyberport",
        payment_method="card",
        total_amount=Decimal("1690.00"),
        total_net=Decimal("1420.17"),
        total_tax=Decimal("269.83"),
        vat_breakdown=[{"rate": "19.00", "net_amount": "1420.17", "tax_amount": "269.83", "gross_amount": "1690.00"}],
        currency="EUR",
        date=datetime(2026, 4, 5, tzinfo=UTC),
    )
    # 3. Business meal (€100 gross -> 70% = €70 deductible)
    r_meal = Receipt(
        telegram_id=501,
        merchant_name="Osteria Berlin",
        document_type="bewirtung",
        payment_method="card",
        total_amount=Decimal("100.00"),
        currency="EUR",
        date=datetime(2026, 5, 1, tzinfo=UTC),
    )
    # 4. Handwerker by card (€200 -> 20% = €40 credit)
    r_hw_card = Receipt(
        telegram_id=501,
        merchant_name="Elektro Meister GmbH",
        payment_method="bank_transfer",
        total_amount=Decimal("200.00"),
        currency="EUR",
        date=datetime(2026, 6, 1, tzinfo=UTC),
    )
    # 5. Handwerker in CASH (€150 -> disallowed!)
    r_hw_cash = Receipt(
        telegram_id=501,
        merchant_name="Bar Handwerker",
        payment_method="cash",
        total_amount=Decimal("150.00"),
        currency="EUR",
        date=datetime(2026, 6, 2, tzinfo=UTC),
    )
    # 6. Non-EUR receipt
    r_usd = Receipt(
        telegram_id=501,
        merchant_name="GitHub Inc.",
        payment_method="card",
        total_amount=Decimal("100.00"),
        currency="USD",
        date=datetime(2026, 7, 1, tzinfo=UTC),
    )
    db_session.add_all([r_groc, r_work, r_meal, r_hw_card, r_hw_cash, r_usd])
    await db_session.flush()

    db_session.add_all(
        [
            LineItem(receipt_id=r_groc.id, name="Groceries", price=Decimal("53.50"), category="Groceries", subcategory="Pantry", vat_rate=Decimal("7.00"), is_tax_deductible=False, deduction_type="none"),
            LineItem(receipt_id=r_work.id, name="ThinkPad X1", price=Decimal("1190.00"), category="Work Equipment", vat_rate=Decimal("19.00"), is_tax_deductible=True, deduction_type="werbungskosten"),
            LineItem(receipt_id=r_work.id, name="Standing Desk", price=Decimal("500.00"), category="Work Equipment", vat_rate=Decimal("19.00"), is_tax_deductible=True, deduction_type="werbungskosten"),
            LineItem(receipt_id=r_meal.id, name="Client Dinner", price=Decimal("100.00"), category="Restaurants", vat_rate=Decimal("19.00"), is_tax_deductible=True, deduction_type="bewirtung_70"),
            LineItem(receipt_id=r_hw_card.id, name="Lamp Installation Labor", price=Decimal("200.00"), category="Handwerker", vat_rate=Decimal("19.00"), is_tax_deductible=True, deduction_type="handwerker_20"),
            LineItem(receipt_id=r_hw_cash.id, name="Cash Repair", price=Decimal("150.00"), category="Handwerker", vat_rate=Decimal("19.00"), is_tax_deductible=True, deduction_type="handwerker_20"),
            LineItem(receipt_id=r_usd.id, name="Copilot Pro", price=Decimal("100.00"), category="Software", is_tax_deductible=True, deduction_type="werbungskosten"),
        ]
    )
    await db_session.commit()

    # Employee with custom 40% marginal rate:
    # Werbungskosten = 1190 + 500 + 70 (70% of 100) = €1,760.00
    # Excess over €1,230 Pauschbetrag = 1760 - 1230 = €530.00
    # Income tax savings = 530 * 0.40 = €212.00
    # Handwerker credit = 20% of €200 (card) = €40.00 (€150 cash excluded!)
    # Total estimated refund = 212 + 40 = €252.00
    report = await calculate_tax_report(
        db=db_session,
        year=2026,
        tax_profile="employee",
        annual_gross_income=None,
        custom_marginal_tax_rate=Decimal("40.00"),
        telegram_id=501,
    )

    assert report.werbungskosten_gross_total == Decimal("1760.00")
    assert report.non_deductible_bewirtung_30 == Decimal("30.00")
    assert report.pauschbetrag_applied == Decimal("1230.00")
    assert report.taxable_income_reduction == Decimal("530.00")
    assert report.income_tax_savings == Decimal("212.00")
    assert report.handwerker_credit == Decimal("40.00")
    assert report.handwerker_cash_disallowed == Decimal("150.00")
    assert report.estimated_total_refund == Decimal("252.00")
    assert len(report.gwg_items) == 1
    assert report.gwg_items[0].item_name == "ThinkPad X1"
    assert any("cash" in w.lower() for w in report.warnings)
    assert len(report.excluded_non_eur) == 1
    assert report.excluded_non_eur[0].currency == "USD"


@pytest.mark.asyncio
async def test_employee_below_pauschbetrag_and_freelancer_vorsteuer_recovery(db_session):
    """
    - Employee below €1,230 Pauschbetrag gets €0 additional Werbungskosten tax refund.
    - Freelancer recovers 100% Vorsteuer (paid MwSt on deductible items) + net Betriebsausgaben tax savings!
    """
    r_office = Receipt(
        telegram_id=602,
        merchant_name="Böttcher AG",
        payment_method="card",
        total_amount=Decimal("238.00"),
        total_net=Decimal("200.00"),
        total_tax=Decimal("38.00"),
        vat_breakdown=[{"rate": "19.00", "net_amount": "200.00", "tax_amount": "38.00", "gross_amount": "238.00"}],
        currency="EUR",
        date=datetime(2026, 2, 20, tzinfo=UTC),
    )
    db_session.add(r_office)
    await db_session.flush()
    db_session.add(
        LineItem(
            receipt_id=r_office.id,
            name="Office Chair Parts",
            price=Decimal("238.00"),
            category="Office Supplies",
            vat_rate=Decimal("19.00"),
            is_tax_deductible=True,
            deduction_type="werbungskosten",
        )
    )
    await db_session.commit()

    # Employee: €238 < €1,230 -> €0 extra income tax savings, €992.00 remaining to reach threshold
    emp_report = await calculate_tax_report(
        db=db_session,
        year=2026,
        tax_profile="employee",
        annual_gross_income=Decimal("60000.00"),
        custom_marginal_tax_rate=None,
        telegram_id=602,
    )
    assert emp_report.taxable_income_reduction == Decimal("0.00")
    assert emp_report.pauschbetrag_remaining == Decimal("992.00")
    assert emp_report.estimated_total_refund == Decimal("0.00")

    # Freelancer at 35% marginal rate:
    # Vorsteuer refund = €38.00 (19% VAT on €200 net)
    # Net Betriebsausgaben = €200.00 -> income tax savings = 200 * 0.35 = €70.00
    # Total freelancer benefit = 38 + 70 = €108.00
    free_report = await calculate_tax_report(
        db=db_session,
        year=2026,
        tax_profile="freelancer",
        annual_gross_income=None,
        custom_marginal_tax_rate=Decimal("35.00"),
        telegram_id=602,
    )
    assert free_report.vorsteuer_recoverable == Decimal("38.00")
    assert free_report.taxable_income_reduction == Decimal("200.00")
    assert free_report.income_tax_savings == Decimal("70.00")
    assert free_report.estimated_total_refund == Decimal("108.00")


@pytest.mark.asyncio
async def test_estg_zone2_default_rate_and_fallback_vat_extraction(db_session):
    """Cover § 32a Zone 2 (€12,349–€17,799), 0% VAT items, total_tax fallback, and default 30% rate."""
    # Zone 2 linear-progressive bracket
    zone2_tax = compute_german_estg_32a_tax(Decimal("15000.00"))
    assert Decimal("300.00") < zone2_tax < Decimal("700.00")

    # 1) Receipt with total_tax only (no vat_breakdown and no item vat_rate)
    # 2) Separate 0% VAT postage receipt + 3) 7% VAT book receipt
    r_fallback = Receipt(
        telegram_id=707,
        merchant_name="Büromarkt Fallback",
        total_amount=Decimal("1400.00"),
        total_tax=Decimal("223.53"),
        currency="EUR",
        date=datetime(2026, 8, 1, tzinfo=UTC),
    )
    r_zero_vat = Receipt(
        telegram_id=707,
        merchant_name="Deutsche Post",
        total_amount=Decimal("100.00"),
        currency="EUR",
        date=datetime(2026, 8, 2, tzinfo=UTC),
    )
    r_item_vat = Receipt(
        telegram_id=707,
        merchant_name="Fachverlag",
        total_amount=Decimal("107.00"),
        currency="EUR",
        date=datetime(2026, 8, 3, tzinfo=UTC),
    )
    db_session.add_all([r_fallback, r_zero_vat, r_item_vat])
    await db_session.flush()
    db_session.add_all(
        [
            LineItem(
                receipt_id=r_fallback.id,
                name="Office Cabinet",
                price=Decimal("1400.00"),
                category="Office Supplies",
                vat_rate=None,
                is_tax_deductible=True,
                deduction_type="werbungskosten",
            ),
            LineItem(
                receipt_id=r_zero_vat.id,
                name="Postage Stamp Bundle",
                price=Decimal("100.00"),
                category="Office Supplies",
                vat_rate=Decimal("0.00"),
                is_tax_deductible=True,
                deduction_type="werbungskosten",
            ),
            LineItem(
                receipt_id=r_item_vat.id,
                name="Tax Law Handbook",
                price=Decimal("107.00"),
                category="Education",
                vat_rate=Decimal("7.00"),
                is_tax_deductible=True,
                deduction_type="education",
            ),
        ]
    )
    await db_session.commit()

    # Neither income nor custom rate passed -> falls back cleanly to default 30% marginal rate
    rep = await calculate_tax_report(
        db=db_session,
        year=2026,
        tax_profile="employee",
        annual_gross_income=None,
        custom_marginal_tax_rate=None,
        telegram_id=707,
    )
    assert rep.rate_source == "default_30pct"
    assert rep.marginal_tax_rate_pct == Decimal("30.00")
    # Total VAT paid = 223.53 (fallback) + 0.00 (0% postage) + 7.00 (derived from 7% item) = 230.53
    assert rep.vat_summary.total_vat_paid == Decimal("230.53")
    # Deductible = (1400 + 100 + 107) - 1230 = 377 * 30% = 113.10
    assert rep.income_tax_savings == Decimal("113.10")
