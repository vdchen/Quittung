import os
import uuid

import aiofiles
from celery.result import AsyncResult
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi_limiter.depends import RateLimiter

from app.api.deps import get_api_key
from app.core.celery_app import celery_app
from app.core.config import settings
from app.tasks.worker import process_receipt_task

router = APIRouter(
    prefix="/receipts",
    tags=["Receipts"],
    dependencies=[Depends(get_api_key)],
)

# Ensure upload directory exists on startup
os.makedirs(settings.UPLOAD_DIR, exist_ok=True)

# Maximum allowed file size in bytes (derived from settings, default 10 MB)
_MAX_BYTES = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024

CONTENT_TYPE_MAP = {
    "application/pdf": "pdf",
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/heic": "heic",
    "image/heif": "heif",
}


def _matches_magic_bytes(header: bytes, content_type: str) -> bool:
    """Verify file signature bytes match the declared MIME type (blocks MIME spoofing)."""
    if content_type == "application/pdf":
        return header.startswith(b"%PDF-")
    if content_type == "image/jpeg":
        return header.startswith(b"\xff\xd8\xff")
    if content_type == "image/png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")
    if content_type == "image/webp":
        return len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP"
    if content_type in ("image/heic", "image/heif"):
        return len(header) >= 12 and header[4:8] == b"ftyp"
    return False


@router.post("/upload", status_code=202, dependencies=[Depends(RateLimiter(times=20, seconds=60))])
async def upload_receipt(
    file: UploadFile = File(...),
    chat_id: int | None = Form(None),  # Accept chat_id from the bot
):
    # 1. MIME type validation aligned with Gemini-supported formats
    if file.content_type not in CONTENT_TYPE_MAP or file.content_type not in settings.SUPPORTED_MIME_TYPES:
        raise HTTPException(status_code=400, detail="Invalid file type")

    # 2. Generate a secure, unique filename to prevent overwrites
    file_extension = CONTENT_TYPE_MAP[file.content_type]
    unique_filename = f"{uuid.uuid4()}.{file_extension}"
    file_path = os.path.join(settings.UPLOAD_DIR, unique_filename)

    # 3. Stream file to disk in 64 KB chunks with magic-byte verification and hard size cap.
    #    This prevents OOM under high concurrency — we never hold the full
    #    payload in RAM. If validation fails or the limit is exceeded, the
    #    partial file is deleted before returning the error response.
    _CHUNK = 65_536  # 64 KB
    total_bytes = 0
    header_checked = False
    try:
        async with aiofiles.open(file_path, "wb") as buffer:
            while chunk := await file.read(_CHUNK):
                if not header_checked:
                    header_checked = True
                    if not _matches_magic_bytes(chunk[:16], file.content_type):
                        raise HTTPException(
                            status_code=400,
                            detail="File content does not match declared MIME type",
                        )
                total_bytes += len(chunk)
                if total_bytes > _MAX_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=f"File too large. Maximum allowed size is {settings.MAX_UPLOAD_SIZE_MB} MB.",
                    )
                await buffer.write(chunk)

        if total_bytes == 0:
            raise HTTPException(status_code=400, detail="Empty file")
    except HTTPException:
        if os.path.exists(file_path):
            os.remove(file_path)
        raise
    except Exception as e:
        if os.path.exists(file_path):
            os.remove(file_path)
        raise HTTPException(status_code=500, detail=f"Failed to save file: {e!s}") from e

    # 4. Trigger Celery Task — pass the PATH, not the bytes
    task = process_receipt_task.delay(file_path, file.content_type, chat_id)

    return {
        "task_id": task.id,
        "status": "Processing started in background",
    }


@router.get("/upload/status/{task_id}")
async def get_task_status(task_id: str):
    task_result = AsyncResult(task_id, app=celery_app)

    response = {
        "task_id": task_id,
        "status": task_result.status,  # e.g., PENDING, SUCCESS, FAILURE
    }

    if task_result.status == "SUCCESS":
        response["result"] = task_result.result
    elif task_result.status == "FAILURE":
        response["error"] = str(task_result.info)

    return response