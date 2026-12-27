import os
import uuid

from celery.result import AsyncResult
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from fastapi_limiter.depends import RateLimiter

from app.api.deps import get_user_or_api_key
from app.core.celery_app import celery_app
from app.models.user import User
from app.tasks.worker import generate_export_task

router = APIRouter(
    prefix="/exports",
    tags=["Exports"],
)


@router.post(
    "/",
    status_code=202,
    dependencies=[Depends(RateLimiter(times=20, seconds=60))],
)
async def trigger_export(
    chat_id: int | None = None,
    current_user: User | None = Depends(get_user_or_api_key),
):
    """
    Initiates an Excel export task for either the authenticated Web Cabinet user
    (JWT) or a specified Telegram chat_id (X-API-Key).
    """
    file_name = f"report_{uuid.uuid4().hex[:8]}.xlsx"

    if current_user is not None:
        task = generate_export_task.delay(file_name, chat_id, current_user.id)
    else:
        task = generate_export_task.delay(file_name, chat_id)

    return {
        "task_id": task.id,
        "message": "Export started",
        "poll_url": f"/api/v1/exports/status/{task.id}",
    }


@router.get("/status/{task_id}")
async def get_export_status(
    task_id: str,
    _auth: User | None = Depends(get_user_or_api_key),
):
    task_result = AsyncResult(task_id, app=celery_app)

    if task_result.state == "PENDING" and task_result.info is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Task not found or expired",
        )

    if task_result.state == "SUCCESS":
        result_data = task_result.result
        if result_data and "file_path" in result_data:
            file_path = result_data.get("file_path")
            if file_path and os.path.exists(file_path):
                return FileResponse(
                    path=file_path,
                    filename="your_expenses.xlsx",
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
        return {"status": "SUCCESS", "message": "File generated but not found on disk."}

    if task_result.state == "FAILURE":
        return {"status": "FAILED", "error": str(task_result.info)}

    return {"status": task_result.state}