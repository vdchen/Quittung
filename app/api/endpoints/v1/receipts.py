import contextlib
import os
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import aiofiles
from celery.result import AsyncResult
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi_limiter.depends import RateLimiter
from sqlalchemy import extract, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user, get_user_or_api_key
from app.core.celery_app import celery_app
from app.core.config import settings
from app.db.session import get_db
from app.models.receipt import LineItem, Receipt
from app.models.user import User
from app.schemas.receipt import LineItemSchema
from app.schemas.receipt_crud import (
    LineItemUpdateRequest,
    PaginatedReceiptsResponse,
    ReceiptCreateRequest,
    ReceiptReadSchema,
    ReceiptUpdateRequest,
    serialize_receipt,
)
from app.tasks.worker import process_receipt_task

router = APIRouter(
    prefix="/receipts",
    tags=["Receipts"],
)

os.makedirs(settings.UPLOAD_DIR, exist_ok=True)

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


async def _get_owned_receipt(db: AsyncSession, receipt_id: int, user_id: int) -> Receipt:
    receipt = (
        await db.execute(
            select(Receipt)
            .where(Receipt.id == receipt_id, Receipt.user_id == user_id)
            .options(selectinload(Receipt.items))
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if receipt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Receipt not found")
    return receipt


@router.get("", response_model=PaginatedReceiptsResponse)
async def list_receipts(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    search: str | None = Query(default=None),
    category: str | None = Query(default=None),
    deductible_only: bool | None = Query(default=None),
    year: int | None = Query(default=None, ge=2000, le=2100),
    month: int | None = Query(default=None, ge=1, le=12),
    date_from: date | None = None,
    date_to: date | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    filters = [Receipt.user_id == current_user.id]

    if year is not None:
        filters.append(extract("year", Receipt.date) == year)
    if month is not None:
        filters.append(extract("month", Receipt.date) == month)
    if date_from is not None:
        filters.append(func.date(Receipt.date) >= date_from)
    if date_to is not None:
        filters.append(func.date(Receipt.date) <= date_to)

    if category:
        cat_subq = select(LineItem.receipt_id).where(LineItem.category == category)
        filters.append(Receipt.id.in_(cat_subq))

    if deductible_only is True:
        ded_subq = select(LineItem.receipt_id).where(LineItem.is_tax_deductible.is_(True))
        filters.append(Receipt.id.in_(ded_subq))
    elif deductible_only is False:
        ded_subq = select(LineItem.receipt_id).where(LineItem.is_tax_deductible.is_(True))
        filters.append(Receipt.id.not_in(ded_subq))

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        item_match = select(LineItem.receipt_id).where(LineItem.name.ilike(pattern))
        filters.append(
            or_(
                Receipt.merchant_name.ilike(pattern),
                Receipt.receipt_number.ilike(pattern),
                Receipt.id.in_(item_match),
            )
        )

    total = (
        await db.execute(select(func.count(Receipt.id)).where(*filters))
    ).scalar_one()

    stmt = (
        select(Receipt)
        .where(*filters)
        .options(selectinload(Receipt.items))
        .order_by(Receipt.date.desc(), Receipt.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = (await db.execute(stmt)).scalars().all()

    return PaginatedReceiptsResponse(
        items=[serialize_receipt(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=ReceiptReadSchema, status_code=status.HTTP_201_CREATED)
async def create_receipt(
    payload: ReceiptCreateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    receipt = Receipt(
        user_id=current_user.id,
        telegram_id=current_user.telegram_id,
        merchant_name=payload.merchant_name,
        merchant_address=payload.merchant_address,
        merchant_vat_id=payload.merchant_vat_id,
        receipt_number=payload.receipt_number,
        document_type=payload.document_type.value,
        payment_method=payload.payment_method.value,
        total_amount=payload.total_amount,
        total_net=payload.total_net,
        total_tax=payload.total_tax,
        tip_amount=payload.tip_amount,
        vat_breakdown=[b.model_dump(mode="json") for b in payload.vat_breakdown],
        currency=payload.currency.strip().upper(),
        date=payload.date or datetime.now(UTC),
        notes=payload.notes,
        status="completed",
    )
    db.add(receipt)
    await db.flush()

    db_items = [
        LineItem(
            receipt_id=receipt.id,
            name=item.name,
            price=item.price,
            category=item.category,
            subcategory=item.subcategory,
            vat_rate=item.vat_rate,
            is_tax_deductible=bool(item.is_tax_deductible),
            deduction_type=item.deduction_type.value if item.deduction_type else "none",
        )
        for item in payload.items
    ]
    db.add_all(db_items)
    await db.commit()

    refreshed = await _get_owned_receipt(db, receipt.id, current_user.id)
    return serialize_receipt(refreshed)


@router.get("/{receipt_id}", response_model=ReceiptReadSchema)
async def get_receipt(
    receipt_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    receipt = await _get_owned_receipt(db, receipt_id, current_user.id)
    return serialize_receipt(receipt)


@router.patch("/{receipt_id}", response_model=ReceiptReadSchema)
async def update_receipt(
    receipt_id: int,
    payload: ReceiptUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    receipt = await _get_owned_receipt(db, receipt_id, current_user.id)
    updates = payload.model_dump(exclude_unset=True)
    for key, val in updates.items():
        if key in ("document_type", "payment_method") and val is not None:
            setattr(receipt, key, val.value)
        elif key == "currency" and val is not None:
            receipt.currency = val.strip().upper()
        else:
            setattr(receipt, key, val)

    await db.commit()
    refreshed = await _get_owned_receipt(db, receipt_id, current_user.id)
    return serialize_receipt(refreshed)


@router.patch("/{receipt_id}/items/{item_id}", response_model=ReceiptReadSchema)
async def update_receipt_line_item(
    receipt_id: int,
    item_id: int,
    payload: LineItemUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    receipt = await _get_owned_receipt(db, receipt_id, current_user.id)
    target_item = next((i for i in receipt.items if i.id == item_id), None)
    if target_item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Line item not found")

    raw_updates = payload.model_dump(exclude_unset=True)
    recalculate_total = raw_updates.pop("recalculate_total", True)

    merged_category = raw_updates.get("category", target_item.category or "Other")
    merged_subcategory = raw_updates.get("subcategory", target_item.subcategory)
    merged_flag = raw_updates.get("is_tax_deductible", target_item.is_tax_deductible)
    fallback_deduction = (
        target_item.deduction_type
        if "category" not in raw_updates and "is_tax_deductible" not in raw_updates
        else None
    )
    merged_deduction = raw_updates.get("deduction_type", fallback_deduction)

    normalized = LineItemSchema(
        name=raw_updates.get("name", target_item.name),
        price=raw_updates.get("price", target_item.price),
        category=merged_category,
        subcategory=merged_subcategory,
        vat_rate=raw_updates.get("vat_rate", target_item.vat_rate),
        is_tax_deductible=merged_flag,
        deduction_type=merged_deduction,
    )

    target_item.name = normalized.name
    target_item.price = normalized.price
    target_item.category = normalized.category
    target_item.subcategory = normalized.subcategory
    target_item.vat_rate = normalized.vat_rate
    target_item.is_tax_deductible = bool(normalized.is_tax_deductible)
    target_item.deduction_type = (
        normalized.deduction_type.value if normalized.deduction_type else "none"
    )

    if "price" in raw_updates and recalculate_total:
        new_total = sum((Decimal(str(i.price)) for i in receipt.items), Decimal("0.00"))
        if new_total >= Decimal("0.00"):
            receipt.total_amount = new_total

    await db.commit()
    refreshed = await _get_owned_receipt(db, receipt_id, current_user.id)
    return serialize_receipt(refreshed)


@router.post("/{receipt_id}/items", response_model=ReceiptReadSchema, status_code=status.HTTP_201_CREATED)
async def add_receipt_line_item(
    receipt_id: int,
    payload: LineItemSchema,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    receipt = await _get_owned_receipt(db, receipt_id, current_user.id)
    new_item = LineItem(
        receipt_id=receipt.id,
        name=payload.name,
        price=payload.price,
        category=payload.category,
        subcategory=payload.subcategory,
        vat_rate=payload.vat_rate,
        is_tax_deductible=bool(payload.is_tax_deductible),
        deduction_type=payload.deduction_type.value if payload.deduction_type else "none",
    )
    db.add(new_item)
    await db.flush()

    new_total = sum((Decimal(str(i.price)) for i in [*receipt.items, new_item]), Decimal("0.00"))
    if new_total >= Decimal("0.00"):
        receipt.total_amount = new_total

    await db.commit()
    refreshed = await _get_owned_receipt(db, receipt_id, current_user.id)
    return serialize_receipt(refreshed)


@router.delete("/{receipt_id}/items/{item_id}", response_model=ReceiptReadSchema)
async def delete_receipt_line_item(
    receipt_id: int,
    item_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    receipt = await _get_owned_receipt(db, receipt_id, current_user.id)
    target_item = next((i for i in receipt.items if i.id == item_id), None)
    if target_item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Line item not found")

    remaining = [i for i in receipt.items if i.id != item_id]
    await db.delete(target_item)
    new_total = sum((Decimal(str(i.price)) for i in remaining), Decimal("0.00"))
    if new_total >= Decimal("0.00"):
        receipt.total_amount = new_total

    await db.commit()
    refreshed = await _get_owned_receipt(db, receipt_id, current_user.id)
    return serialize_receipt(refreshed)


@router.delete("/{receipt_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_receipt(
    receipt_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    receipt = await _get_owned_receipt(db, receipt_id, current_user.id)
    if receipt.file_path and os.path.exists(receipt.file_path):
        with contextlib.suppress(OSError):
            os.remove(receipt.file_path)
    await db.delete(receipt)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/upload",
    status_code=202,
    dependencies=[Depends(RateLimiter(times=20, seconds=60))],
)
async def upload_receipt(
    file: UploadFile = File(...),
    chat_id: int | None = Form(None),
    current_user: User | None = Depends(get_user_or_api_key),
):
    if (
        file.content_type not in CONTENT_TYPE_MAP
        or file.content_type not in settings.SUPPORTED_MIME_TYPES
    ):
        raise HTTPException(status_code=400, detail="Invalid file type")

    file_extension = CONTENT_TYPE_MAP[file.content_type]
    unique_filename = f"{uuid.uuid4()}.{file_extension}"
    file_path = os.path.join(settings.UPLOAD_DIR, unique_filename)

    _CHUNK = 65_536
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

    if current_user is not None:
        task = process_receipt_task.delay(file_path, file.content_type, chat_id, current_user.id)
    else:
        task = process_receipt_task.delay(file_path, file.content_type, chat_id)

    return {
        "task_id": task.id,
        "status": "Processing started in background",
    }


@router.get("/upload/status/{task_id}")
async def get_task_status(
    task_id: str,
    _auth: User | None = Depends(get_user_or_api_key),
):
    task_result = AsyncResult(task_id, app=celery_app)

    response = {
        "task_id": task_id,
        "status": task_result.status,
    }

    if task_result.status == "SUCCESS":
        response["result"] = task_result.result
    elif task_result.status == "FAILURE":
        response["error"] = str(task_result.info)

    return response