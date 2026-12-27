from decimal import Decimal

import pytest

from tests.utils import get_url


@pytest.mark.asyncio
async def test_analytics_summary_and_tax_simulation_endpoints(client):
    """
    Verify Dashboard analytics (KPIs, Refundable vs Non-Refundable split,
    Groceries subcategory drill-down, monthly trend) and Tax Calculator API endpoints.
    """
    reg = await client.post(
        get_url("/auth/register"),
        json={
            "email": "analytics@example.de",
            "password": "AnalyticsPassword2026!",
            "full_name": "Analytics User",
        },
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    # Seed 1 supermarket receipt with 2 subcategories + 1 office supplies invoice
    r1 = await client.post(
        get_url("/receipts"),
        headers=headers,
        json={
            "merchant_name": "ALDI Nord",
            "payment_method": "card",
            "total_amount": "21.40",
            "total_net": "20.00",
            "total_tax": "1.40",
            "currency": "EUR",
            "date": "2026-03-15T12:00:00Z",
            "vat_breakdown": [
                {"rate": "7.00", "net_amount": "20.00", "tax_amount": "1.40", "gross_amount": "21.40"}
            ],
            "items": [
                {"name": "Sourdough Bread", "price": "4.40", "category": "Groceries", "subcategory": "Bakery", "vat_rate": "7.00"},
                {"name": "Bio Gouda", "price": "17.00", "category": "Groceries", "subcategory": "Dairy", "vat_rate": "7.00"},
            ],
        },
    )
    assert r1.status_code == 201

    r2 = await client.post(
        get_url("/receipts"),
        headers=headers,
        json={
            "merchant_name": "Alternate GmbH",
            "payment_method": "card",
            "total_amount": "1785.00",
            "total_net": "1500.00",
            "total_tax": "285.00",
            "currency": "EUR",
            "date": "2026-04-02T09:00:00Z",
            "vat_breakdown": [
                {"rate": "19.00", "net_amount": "1500.00", "tax_amount": "285.00", "gross_amount": "1785.00"}
            ],
            "items": [
                {
                    "name": "4K Studio Monitor",
                    "price": "1785.00",
                    "category": "Work Equipment",
                    "vat_rate": "19.00",
                    "is_tax_deductible": True,
                    "deduction_type": "werbungskosten",
                }
            ],
        },
    )
    assert r2.status_code == 201

    # 1. GET /analytics/summary
    summary_resp = await client.get(get_url("/analytics/summary?year=2026"), headers=headers)
    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert Decimal(str(summary["total_spent"])) == Decimal("1806.40")
    assert Decimal(str(summary["total_vat_paid"])) == Decimal("286.40")
    assert Decimal(str(summary["deductible_spent"])) == Decimal("1785.00")
    assert Decimal(str(summary["non_deductible_spent"])) == Decimal("21.40")
    assert summary["receipt_count"] == 2

    # Check Groceries subcategory drill-down
    groceries_cat = next(c for c in summary["by_category"] if c["category"] == "Groceries")
    assert Decimal(str(groceries_cat["total_spent"])) == Decimal("21.40")
    sub_names = {s["subcategory"] for s in groceries_cat["subcategories"]}
    assert sub_names == {"Bakery", "Dairy"}

    # 2. GET /tax/summary (uses user's saved profile)
    tax_resp = await client.get(get_url("/tax/summary?year=2026"), headers=headers)
    assert tax_resp.status_code == 200
    tax_data = tax_resp.json()
    assert Decimal(str(tax_data["vat_summary"]["total_vat_paid"])) == Decimal("286.40")
    assert Decimal(str(tax_data["werbungskosten_gross_total"])) == Decimal("1785.00")

    # 3. POST /tax/simulate (interactive Freelancer simulation)
    sim_resp = await client.post(
        get_url("/tax/simulate"),
        headers=headers,
        json={
            "year": 2026,
            "tax_profile": "freelancer",
            "custom_marginal_tax_rate": "40.00",
        },
    )
    assert sim_resp.status_code == 200
    sim = sim_resp.json()
    # Freelancer recovers €285.00 Vorsteuer + 40% of €1,500.00 net (€600.00) = €885.00
    assert Decimal(str(sim["vorsteuer_recoverable"])) == Decimal("285.00")
    assert Decimal(str(sim["income_tax_savings"])) == Decimal("600.00")
    assert Decimal(str(sim["estimated_total_refund"])) == Decimal("885.00")
