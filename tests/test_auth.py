from decimal import Decimal

import pytest

from tests.utils import get_url


@pytest.mark.asyncio
async def test_register_login_me_and_profile_update(client):
    """End-to-end auth lifecycle: register -> httpOnly cookie -> /me -> update profile -> login."""
    reg_resp = await client.post(
        get_url("/auth/register"),
        json={
            "email": "anna.steuer@example.de",
            "password": "SecurePassword2026!",
            "full_name": "Anna Steuer",
        },
    )
    assert reg_resp.status_code == 201
    data = reg_resp.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"
    assert data["user"]["email"] == "anna.steuer@example.de"
    assert data["user"]["tax_profile"] == "employee"
    assert "quittung_refresh_token" in reg_resp.cookies

    # Duplicate registration must return 409 Conflict
    dup_resp = await client.post(
        get_url("/auth/register"),
        json={
            "email": "ANNA.STEUER@example.de",
            "password": "AnotherPassword2026!",
            "full_name": "Duplicate",
        },
    )
    assert dup_resp.status_code == 409

    token = data["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # GET /auth/me
    me_resp = await client.get(get_url("/auth/me"), headers=headers)
    assert me_resp.status_code == 200
    assert me_resp.json()["full_name"] == "Anna Steuer"

    # PATCH /auth/me — configure German tax profile
    patch_resp = await client.patch(
        get_url("/auth/me"),
        headers=headers,
        json={
            "tax_profile": "freelancer",
            "annual_gross_income": "78500.00",
            "custom_marginal_tax_rate": "38.50",
        },
    )
    assert patch_resp.status_code == 200
    updated = patch_resp.json()
    assert updated["tax_profile"] == "freelancer"
    assert Decimal(str(updated["annual_gross_income"])) == Decimal("78500.00")
    assert Decimal(str(updated["custom_marginal_tax_rate"])) == Decimal("38.50")

    # Wrong password login -> 401
    bad_login = await client.post(
        get_url("/auth/login"),
        json={"email": "anna.steuer@example.de", "password": "WrongPassword!"},
    )
    assert bad_login.status_code == 401

    # Valid login -> 200
    ok_login = await client.post(
        get_url("/auth/login"),
        json={"email": "anna.steuer@example.de", "password": "SecurePassword2026!"},
    )
    assert ok_login.status_code == 200
    assert "access_token" in ok_login.json()


@pytest.mark.asyncio
async def test_refresh_token_rotation_and_logout_revocation(client):
    """Verify refresh token rotation issues a new token and revokes the consumed JTI."""
    reg_resp = await client.post(
        get_url("/auth/register"),
        json={
            "email": "rotate@example.de",
            "password": "RotatePassword2026!",
            "full_name": "Rotate User",
        },
    )
    assert reg_resp.status_code == 201
    first_refresh_cookie = reg_resp.cookies["quittung_refresh_token"]

    # Refresh succeeds and rotates cookie
    client.cookies.set("quittung_refresh_token", first_refresh_cookie)
    refresh_resp = await client.post(get_url("/auth/refresh"))
    assert refresh_resp.status_code == 200
    second_refresh_cookie = refresh_resp.cookies["quittung_refresh_token"]
    assert second_refresh_cookie != first_refresh_cookie

    # Replaying the old rotated refresh cookie must fail with 401
    client.cookies.set("quittung_refresh_token", first_refresh_cookie)
    replay_resp = await client.post(get_url("/auth/refresh"))
    assert replay_resp.status_code == 401

    # Logout revokes the active refresh token
    client.cookies.set("quittung_refresh_token", second_refresh_cookie)
    logout_resp = await client.post(get_url("/auth/logout"))
    assert logout_resp.status_code == 200

    client.cookies.set("quittung_refresh_token", second_refresh_cookie)
    after_logout_resp = await client.post(get_url("/auth/refresh"))
    assert after_logout_resp.status_code == 401


@pytest.mark.asyncio
async def test_auth_validation_and_invalid_jwt_rejected(client):
    """Weak passwords and invalid Bearer tokens are rejected cleanly."""
    weak = await client.post(
        get_url("/auth/register"),
        json={"email": "weak@example.de", "password": "123", "full_name": "Weak"},
    )
    assert weak.status_code == 422

    unauth = await client.get(
        get_url("/auth/me"),
        headers={"Authorization": "Bearer not.a.valid.jwt"},
    )
    assert unauth.status_code == 401
