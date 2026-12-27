import os
import time
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import patch

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models.receipt import Receipt
from app.tasks.worker import cleanup_uploads_task


@pytest.mark.asyncio
async def test_cleanup_uploads_task_deletes_old_files_and_clears_db_file_path(
    db_session, tmp_path
):
    """
    Verify cleanup_uploads_task deletes files older than UPLOAD_CLEANUP_HOURS,
    keeps recent files, and nulls out Receipt.file_path in PostgreSQL for deleted files.
    """
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()

    old_file = upload_dir / "old_receipt.jpg"
    old_file.write_text("old content")

    new_file = upload_dir / "new_receipt.jpg"
    new_file.write_text("new content")

    past_time = time.time() - (settings.UPLOAD_CLEANUP_HOURS + 2) * 3600
    os.utime(str(old_file), (past_time, past_time))

    old_receipt = Receipt(
        telegram_id=111,
        merchant_name="Old Shop",
        total_amount=Decimal("15.00"),
        currency="EUR",
        date=datetime(2026, 1, 1, tzinfo=UTC),
        file_path=str(old_file),
        status="completed",
    )
    new_receipt = Receipt(
        telegram_id=111,
        merchant_name="New Shop",
        total_amount=Decimal("25.00"),
        currency="EUR",
        date=datetime(2026, 1, 2, tzinfo=UTC),
        file_path=str(new_file),
        status="completed",
    )
    db_session.add_all([old_receipt, new_receipt])
    await db_session.commit()

    with (
        patch("app.tasks.worker.settings.UPLOAD_DIR", str(upload_dir)),
        patch("app.tasks.worker.async_session_maker") as mock_session_factory,
    ):
        mock_session_factory.return_value.__aenter__.return_value = db_session
        result = await cleanup_uploads_task()

    assert result["status"] == "success"
    assert result["deleted_count"] == 1
    assert not old_file.exists()
    assert new_file.exists()

    await db_session.commit()
    db_session.expire_all()

    refreshed_old = (
        await db_session.execute(select(Receipt).where(Receipt.merchant_name == "Old Shop"))
    ).scalar_one()
    refreshed_new = (
        await db_session.execute(select(Receipt).where(Receipt.merchant_name == "New Shop"))
    ).scalar_one()

    assert refreshed_old.file_path is None
    assert refreshed_new.file_path == str(new_file)


def test_cleanup_uploads_task_skips_missing_directory(tmp_path):
    """Verify cleanup_uploads_task returns skipped cleanly if UPLOAD_DIR does not exist."""
    missing_dir = tmp_path / "does_not_exist"
    with patch("app.tasks.worker.settings.UPLOAD_DIR", str(missing_dir)):
        result = cleanup_uploads_task()
    assert result["status"] == "skipped"
