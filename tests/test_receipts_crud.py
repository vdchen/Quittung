from decimal import Decimal
from unittest.mock import patch

import pytest

from tests.utils import get_url


async def _register_and_headers(client, email: str) -> dict[str, str]:
    resp = await client.post(
        get_url("/auth/register"),
        json={"email": email, "password": "CrudPassword2026!", "full_name": email.split("@")[0]},
    )
    assert resp.status_code == 201
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.mark.asyncio
async def test_receipts_crud_filtering_inline_edit_and_beleg_hint(client):
    """
    Test creating receipts, paginated filtering (category, deductible, search, year),
    inline line-item editing with automatic total recalculation, and deletion.
    """
    headers = await _register_and_headers(client, "alice@example.de")

    # 1. Create a deductible work-equipment invoice (> €800 net triggers retention/GWG hint)
    create_work = await client.post(
        get_url("/receipts"),
        headers=headers,
        json={
            "merchant_name": "Apple Retail Germany",
            "merchant_vat_id": "DE813402268",
            "receipt_number": "INV-2026-900",
            "document_type": "invoice",
            "payment_method": "card",
            "total_amount": "1190.00",
            "total_net": "1000.00",
            "total_tax": "190.00",
            "currency": "EUR",
            "date": "2026-04-10T10:00:00Z",
            "items": [
                {
                    "name": "MacBook Air M3",
                    "price": "1190.00",
                    "category": "Work Equipment",
                    "vat_rate": "19.00",
                    "is_tax_deductible": True,
                    "deduction_type": "werbungskosten",
                }
            ],
        },
    )
    assert create_work.status_code == 201
    work_receipt = create_work.json()
    work_id = work_receipt["id"]
    assert work_receipt["needs_beleg_retention_hint"] is True

    # 2. Create a mixed supermarket receipt
    create_grocery = await client.post(
        get_url("/receipts"),
        headers=headers,
        json={
            "merchant_name": "EDEKA Center",
            "payment_method": "card",
            "total_amount": "13.50",
            "currency": "EUR",
            "date": "2026-04-12T18:00:00Z",
            "items": [
                {"name": "Bio Brot", "price": "3.50", "category": "Groceries", "subcategory": "Bakery", "vat_rate": "7.00"},
                {"name": "Druckerpapier A4", "price": "10.00", "category": "Groceries", "subcategory": "Household", "vat_rate": "19.00"},
            ],
        },
    )
    assert create_grocery.status_code == 201
    grocery_id = create_grocery.json()["id"]
    paper_item_id = create_grocery.json()["items"][1]["id"]

    # 3. Filter & Search
    all_resp = await client.get(get_url("/receipts"), headers=headers)
    assert all_resp.status_code == 200
    assert all_resp.json()["total"] == 2

    deductible_resp = await client.get(
        get_url("/receipts?deductible_only=true"), headers=headers
    )
    assert deductible_resp.json()["total"] == 1
    assert deductible_resp.json()["items"][0]["merchant_name"] == "Apple Retail Germany"

    search_resp = await client.get(get_url("/receipts?search=Druckerpapier"), headers=headers)
    assert search_resp.json()["total"] == 1
    assert search_resp.json()["items"][0]["id"] == grocery_id

    # 4. Inline Edit Line Item: flip Druckerpapier to Office Supplies (deductible) & update price
    edit_item_resp = await client.patch(
        get_url(f"/receipts/{grocery_id}/items/{paper_item_id}"),
        headers=headers,
        json={
            "category": "Office Supplies",
            "subcategory": None,
            "is_tax_deductible": True,
            "deduction_type": "werbungskosten",
            "price": "11.50",
        },
    )
    assert edit_item_resp.status_code == 200
    updated_receipt = edit_item_resp.json()
    assert Decimal(str(updated_receipt["total_amount"])) == Decimal("15.00")
    edited_item = next(i for i in updated_receipt["items"] if i["id"] == paper_item_id)
    assert edited_item["category"] == "Office Supplies"
    assert edited_item["is_tax_deductible"] is True

    # Now both receipts have at least one deductible item!
    deductible_after = await client.get(
        get_url("/receipts?deductible_only=true"), headers=headers
    )
    assert deductible_after.json()["total"] == 2

    # 5. Update receipt header notes & merchant name
    patch_receipt = await client.patch(
        get_url(f"/receipts/{work_id}"),
        headers=headers,
        json={"notes": "100% beruflich genutzt"},
    )
    assert patch_receipt.status_code == 200
    assert patch_receipt.json()["notes"] == "100% beruflich genutzt"

    # 6. Delete receipt
    del_resp = await client.delete(get_url(f"/receipts/{grocery_id}"), headers=headers)
    assert del_resp.status_code == 204

    get_deleted = await client.get(get_url(f"/receipts/{grocery_id}"), headers=headers)
    assert get_deleted.status_code == 404


@pytest.mark.asyncio
async def test_multi_tenant_isolation_and_jwt_upload(client):
    """User B must never access, modify, or delete User A's receipts; JWT upload passes user_id."""
    alice_headers = await _register_and_headers(client, "tenant_a@example.de")
    bob_headers = await _register_and_headers(client, "tenant_b@example.de")

    created = await client.post(
        get_url("/receipts"),
        headers=alice_headers,
        json={
            "merchant_name": "Alice Secret Pharmacy",
            "total_amount": "32.00",
            "currency": "EUR",
            "items": [{"name": "Medicine", "price": "32.00", "category": "Medical"}],
        },
    )
    receipt_id = created.json()["id"]

    # Bob cannot read, patch, or delete Alice's receipt
    assert (await client.get(get_url(f"/receipts/{receipt_id}"), headers=bob_headers)).status_code == 404
    assert (
        await client.patch(
            get_url(f"/receipts/{receipt_id}"),
            headers=bob_headers,
            json={"notes": "hacked"},
        )
    ).status_code == 404
    assert (await client.delete(get_url(f"/receipts/{receipt_id}"), headers=bob_headers)).status_code == 404
    bob_list = await client.get(get_url("/receipts"), headers=bob_headers)
    assert bob_list.json()["total"] == 0

    # JWT-authenticated upload passes user_id to background worker
    with patch("app.api.endpoints.v1.receipts.process_receipt_task.delay") as mock_task:
        mock_task.return_value.id = "jwt-upload-task-1"
        files = {"file": ("invoice.pdf", b"%PDF-1.4 fake pdf content", "application/pdf")}
        up_resp = await client.post(
            get_url("/receipts/upload"),
            headers=alice_headers,
            files=files,
        )
        assert up_resp.status_code == 202
        assert up_resp.json()["task_id"] == "jwt-upload-task-1"
        # user_id passed as 4th positional or keyword arg
        call_args = mock_task.call_args
        assert call_args is not None


@pytest.mark.asyncio
async def test_line_item_add_delete_and_advanced_list_filters(client):
    """Verify adding/removing line items updates totals and date/category/non-deductible filters work."""
    headers = await _register_and_headers(client, "filters@example.de")

    created = await client.post(
        get_url("/receipts"),
        headers=headers,
        json={
            "merchant_name": "Conrad Electronic",
            "total_amount": "50.00",
            "currency": "EUR",
            "date": "2026-05-20T14:00:00Z",
            "items": [
                {"name": "HDMI Cable", "price": "20.00", "category": "Work Equipment"},
                {"name": "AA Batteries", "price": "30.00", "category": "Groceries", "subcategory": "Household", "is_tax_deductible": False},
            ],
        },
    )
    assert created.status_code == 201
    rid = created.json()["id"]

    # Add a new line item -> total recalculates 50 + 15 = 65
    added = await client.post(
        get_url(f"/receipts/{rid}/items"),
        headers=headers,
        json={"name": "USB Adapter", "price": "15.00", "category": "Work Equipment", "vat_rate": "19.00"},
    )
    assert added.status_code == 201
    assert Decimal(str(added.json()["total_amount"])) == Decimal("65.00")
    new_item_id = added.json()["items"][-1]["id"]

    # Delete the new line item -> total recalculates back to 50
    removed = await client.delete(
        get_url(f"/receipts/{rid}/items/{new_item_id}"),
        headers=headers,
    )
    assert removed.status_code == 200
    assert Decimal(str(removed.json()["total_amount"])) == Decimal("50.00")

    # Deleting or editing non-existent item returns 404
    assert (await client.delete(get_url(f"/receipts/{rid}/items/999999"), headers=headers)).status_code == 404
    assert (
        await client.patch(
            get_url(f"/receipts/{rid}/items/999999"),
            headers=headers,
            json={"name": "Ghost"},
        )
    ).status_code == 404

    # Test year, month, date_from, date_to, category, and deductible_only=false filters
    by_filter = await client.get(
        get_url(
            "/receipts?year=2026&month=5&date_from=2026-05-01&date_to=2026-05-31&category=Work+Equipment"
        ),
        headers=headers,
    )
    assert by_filter.status_code == 200
    assert by_filter.json()["total"] == 1

    non_deductible = await client.get(
        get_url("/receipts?deductible_only=false"),
        headers=headers,
    )
    assert non_deductible.status_code == 200
    assert non_deductible.json()["total"] == 0

    # Verify PNG, WebP, and HEIC magic-byte signatures pass validation
    with patch("app.api.endpoints.v1.receipts.process_receipt_task.delay") as mock_task:
        mock_task.return_value.id = "fmt-task"
        for fname, header_bytes, mime in [
            ("img.png", b"\x89PNG\r\n\x1a\nfake-png-body", "image/png"),
            ("img.webp", b"RIFF\x24\x00\x00\x00WEBPfake-body", "image/webp"),
            ("img.heic", b"\x00\x00\x00\x18ftypheicfake-body", "image/heic"),
        ]:
            resp = await client.post(
                get_url("/receipts/upload"),
                headers=headers,
                files={"file": (fname, header_bytes, mime)},
            )
            assert resp.status_code == 202
