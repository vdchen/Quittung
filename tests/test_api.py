from unittest.mock import patch

import pytest

from app.core.config import settings
from tests.utils import get_url

AUTH_HEADERS = {"X-API-Key": settings.API_KEY}


@pytest.mark.asyncio
async def test_upload_receipt_endpoint(client):
    with patch("app.api.endpoints.v1.receipts.process_receipt_task.delay") as mock_task:
        mock_task.return_value.id = "fake-task-id"
        files = {"file": ("test.jpg", b"\xff\xd8\xff\xe0fake-image-content", "image/jpeg")}
        data = {"chat_id": "12345"}

        response = await client.post(
            get_url("/receipts/upload"),
            files=files,
            data=data,
            headers=AUTH_HEADERS,
        )

        assert response.status_code == 202
        assert response.json()["task_id"] == "fake-task-id"
        mock_task.assert_called_once()


@pytest.mark.asyncio
async def test_upload_receipt_spoofed_mime_rejected(client):
    """Verify files whose magic bytes do not match declared MIME type are rejected with 400."""
    files = {"file": ("evil.jpg", b"<html>not a real jpeg</html>", "image/jpeg")}
    response = await client.post(
        get_url("/receipts/upload"),
        files=files,
        headers=AUTH_HEADERS,
    )
    assert response.status_code == 400
    assert "does not match" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_upload_receipt_empty_file_rejected(client):
    """Verify empty uploads are rejected with 400."""
    files = {"file": ("empty.pdf", b"", "application/pdf")}
    response = await client.post(
        get_url("/receipts/upload"),
        files=files,
        headers=AUTH_HEADERS,
    )
    assert response.status_code == 400
    assert "empty" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_get_export_status_not_found(client):
    fake_task_id = "non-existent-id"
    with patch("app.api.endpoints.v1.exports.AsyncResult") as mock_result:
        mock_result.return_value.state = "PENDING"
        mock_result.return_value.info = None

        response = await client.get(
            get_url(f"/exports/status/{fake_task_id}"),
            headers=AUTH_HEADERS,
        )
        assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_export_status_success(client, tmp_path):
    fake_file = tmp_path / "test.xlsx"
    fake_file.write_text("dummy data")

    with patch("app.api.endpoints.v1.exports.AsyncResult") as mock_res:
        mock_res.return_value.state = "SUCCESS"
        mock_res.return_value.result = {"file_path": str(fake_file)}

        response = await client.get(
            get_url("/exports/status/some-id"),
            headers=AUTH_HEADERS,
        )
        assert response.status_code == 200
        assert (
            response.headers["content-type"]
            == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )


@pytest.mark.asyncio
async def test_get_export_status_failure(client):
    with patch("app.api.endpoints.v1.exports.AsyncResult") as mock_res:
        mock_res.return_value.state = "FAILURE"
        mock_res.return_value.info = "Database connection error"

        response = await client.get(
            get_url("/exports/status/fail-id"),
            headers=AUTH_HEADERS,
        )
        assert response.status_code == 200
        assert response.json()["status"] == "FAILED"


@pytest.mark.asyncio
async def test_trigger_export_and_in_progress_or_missing_disk_file(client):
    """Verify POST /exports queues background task and handles STARTED and purged-file states."""
    with patch("app.api.endpoints.v1.exports.generate_export_task.delay") as mock_delay:
        mock_delay.return_value.id = "exp-123"
        trig = await client.post(get_url("/exports/?chat_id=42"), headers=AUTH_HEADERS)
        assert trig.status_code == 202
        assert trig.json()["task_id"] == "exp-123"

    with patch("app.api.endpoints.v1.exports.AsyncResult") as mock_res:
        mock_res.return_value.state = "STARTED"
        mock_res.return_value.info = {"step": "building"}
        in_prog = await client.get(get_url("/exports/status/exp-123"), headers=AUTH_HEADERS)
        assert in_prog.status_code == 200
        assert in_prog.json()["status"] == "STARTED"

    with patch("app.api.endpoints.v1.exports.AsyncResult") as mock_res:
        mock_res.return_value.state = "SUCCESS"
        mock_res.return_value.result = {"file_path": "/nonexistent/purged.xlsx"}
        purged = await client.get(get_url("/exports/status/exp-123"), headers=AUTH_HEADERS)
        assert purged.status_code == 200
        assert "not found on disk" in purged.json()["message"]


@pytest.mark.asyncio
async def test_upload_receipt_invalid_type(client):
    files = {"file": ("test.txt", b"hello world", "text/plain")}
    response = await client.post(
        get_url("/receipts/upload"),
        files=files,
        headers=AUTH_HEADERS,
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid file type"


@pytest.mark.asyncio
async def test_get_receipt_status_success(client):
    with patch("app.api.endpoints.v1.receipts.AsyncResult") as mock_res:
        mock_res.return_value.status = "SUCCESS"
        mock_res.return_value.result = {"receipt_id": 1, "merchant": "REWE"}

        response = await client.get(
            get_url("/receipts/upload/status/task-123"),
            headers=AUTH_HEADERS,
        )
        assert response.status_code == 200
        assert response.json()["result"]["merchant"] == "REWE"


@pytest.mark.asyncio
async def test_get_receipt_status_failure(client):
    with patch("app.api.endpoints.v1.receipts.AsyncResult") as mock_res:
        mock_res.return_value.status = "FAILURE"
        mock_res.return_value.info = "OCR Engine Timeout"

        response = await client.get(
            get_url("/receipts/upload/status/task-fail"),
            headers=AUTH_HEADERS,
        )
        assert response.json().get("error") == "OCR Engine Timeout"


@pytest.mark.asyncio
async def test_unauthorized_access(client):
    """Verify that requests without a valid API Key are rejected."""
    response = await client.get(get_url("/receipts/upload/status/any-task"))
    assert response.status_code == 403
    assert response.json()["detail"] == "Could not validate API Key"


@pytest.mark.asyncio
async def test_upload_receipt_too_large(client):
    """Verify that files exceeding MAX_UPLOAD_SIZE_MB are rejected with 413."""
    oversized_bytes = b"%PDF-1.4" + b"X" * (settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024)
    files = {"file": ("big.pdf", oversized_bytes, "application/pdf")}

    response = await client.post(
        get_url("/receipts/upload"),
        files=files,
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 413
    assert "too large" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_health_check_ok(client):
    """Verify /health returns 200 when Redis and PostgreSQL are reachable."""
    response = await client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["checks"]["redis"] == "ok"
    assert body["checks"]["database"] == "ok"


@pytest.mark.asyncio
async def test_health_check_degraded_returns_503(client):
    """Verify /health returns HTTP 503 when a backing dependency is unreachable."""
    with patch("app.main.redis.from_url", side_effect=ConnectionError("Redis down")):
        response = await client.get("/health")
        assert response.status_code == 503
        body = response.json()
        assert body["status"] == "degraded"
        assert body["checks"]["redis"] == "error"