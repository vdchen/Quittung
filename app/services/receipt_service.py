from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models.receipt import LineItem, Receipt
from app.models.user import User
from app.schemas.receipt import ReceiptExtractionSchema

logger = get_logger(__name__)


async def save_extracted_receipt(
    db: AsyncSession,
    extraction: ReceiptExtractionSchema,
    telegram_id: int | None,
    file_path: str | None = None,
    user_id: int | None = None,
) -> Receipt | None:
    """
    Orchestrates the creation of a Receipt and its associated LineItems.
    Automatically links user_id if telegram_id belongs to a linked web User.
    Returns None if the receipt is a duplicate (same owner, merchant, amount, date).
    """
    resolved_user_id = user_id
    resolved_telegram_id = telegram_id

    if resolved_user_id is None and resolved_telegram_id is not None:
        linked_user = (
            await db.execute(select(User).where(User.telegram_id == resolved_telegram_id))
        ).scalar_one_or_none()
        if linked_user is not None:
            resolved_user_id = linked_user.id
    elif resolved_user_id is not None and resolved_telegram_id is None:
        owner = (
            await db.execute(select(User).where(User.id == resolved_user_id))
        ).scalar_one_or_none()
        if owner is not None and owner.telegram_id is not None:
            resolved_telegram_id = owner.telegram_id

    if await is_duplicate(
        db,
        telegram_id=resolved_telegram_id,
        extraction=extraction,
        user_id=resolved_user_id,
    ):
        logger.info(
            "duplicate_receipt_detected",
            telegram_id=resolved_telegram_id,
            user_id=resolved_user_id,
        )
        return None

    try:
        valid_date = extraction.date or datetime.now(UTC)
        serialized_vat = [b.model_dump(mode="json") for b in extraction.vat_breakdown]

        new_receipt = Receipt(
            user_id=resolved_user_id,
            telegram_id=resolved_telegram_id,
            merchant_name=extraction.merchant_name,
            merchant_address=extraction.merchant_address,
            merchant_vat_id=extraction.merchant_vat_id,
            receipt_number=extraction.receipt_number,
            document_type=extraction.document_type.value,
            payment_method=extraction.payment_method.value,
            total_amount=extraction.total_amount,
            total_net=extraction.total_net,
            total_tax=extraction.total_tax,
            tip_amount=extraction.tip_amount,
            vat_breakdown=serialized_vat,
            currency=extraction.currency,
            date=valid_date,
            file_path=file_path,
            status="completed",
        )

        db.add(new_receipt)
        await db.flush()

        line_items = [
            LineItem(
                receipt_id=new_receipt.id,
                name=item.name,
                price=item.price,
                category=item.category,
                subcategory=item.subcategory,
                vat_rate=item.vat_rate,
                is_tax_deductible=bool(item.is_tax_deductible),
                deduction_type=item.deduction_type.value if item.deduction_type else "none",
            )
            for item in extraction.items
        ]

        db.add_all(line_items)
        await db.commit()

        await db.refresh(new_receipt, attribute_names=["items"])

        logger.info(
            "receipt_saved",
            receipt_id=new_receipt.id,
            merchant=new_receipt.merchant_name,
            user_id=resolved_user_id,
        )
        return new_receipt

    except IntegrityError as e:
        await db.rollback()
        error_msg = str(e).lower()
        if (
            "unique" in error_msg
            or "duplicate" in error_msg
            or "uq_receipt_duplicate" in error_msg
            or "uq_user_receipt_duplicate" in error_msg
        ):
            logger.info(
                "duplicate_receipt_blocked_by_db",
                telegram_id=resolved_telegram_id,
                user_id=resolved_user_id,
            )
            return None
        logger.error("receipt_integrity_error", error=str(e))
        raise
    except Exception as e:
        await db.rollback()
        logger.error("receipt_save_failed", error=str(e))
        raise


async def is_duplicate(
    db: AsyncSession,
    telegram_id: int | None,
    extraction: ReceiptExtractionSchema,
    user_id: int | None = None,
) -> bool:
    if extraction.date is None:
        return False

    owner_clauses = []
    if user_id is not None:
        owner_clauses.append(Receipt.user_id == user_id)
    if telegram_id is not None:
        owner_clauses.append(Receipt.telegram_id == telegram_id)

    if owner_clauses:
        owner_filter = or_(*owner_clauses)
    else:
        owner_filter = Receipt.telegram_id.is_(None) & Receipt.user_id.is_(None)

    stmt = select(Receipt).where(
        owner_filter,
        Receipt.merchant_name == extraction.merchant_name,
        Receipt.total_amount == extraction.total_amount,
        Receipt.date == extraction.date,
    )
    result = await db.execute(stmt)
    return result.scalars().first() is not None