import pytest


def test_package_semver_version():
    """Verify single source of truth Semantic Version string is 2.0.0."""
    from app.__version__ import __version__

    assert __version__ == "2.0.0"


@pytest.mark.asyncio
async def test_root_and_health_expose_version(client):
    """Verify GET / and GET /health expose the software version in JSON payloads."""
    root_resp = await client.get("/")
    assert root_resp.status_code == 200
    assert root_resp.json()["version"] == "2.0.0"

    health_resp = await client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["version"] == "2.0.0"
    assert client._transport.app.version == "2.0.0"
