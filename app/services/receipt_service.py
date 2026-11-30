from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.models.receipt import LineItem, Receipt
from app.schemas.receipt import ReceiptExtractionSchema

logger = get_logger(__name__)


async def save_extracted_receipt(
    db: AsyncSession,
    extraction: ReceiptExtractionSchema,
    telegram_id: int | None,
    file_path: str | None = None,
) -> Receipt | None:
    """
    Orchestrates the creation of a Receipt and its associated LineItems.
    Returns None if the receipt is a duplicate (same merchant, amount, date).
    """
    if await is_duplicate(db, telegram_id, extraction):
        logger.info("duplicate_receipt_detected", telegram_id=telegram_id)
        return None

    try:
        valid_date = extraction.date or datetime.now(UTC)

        new_receipt = Receipt(
            telegram_id=telegram_id,
            merchant_name=extraction.merchant_name,
            total_amount=extraction.total_amount,
            currency=extraction.currency,
            date=valid_date,
            file_path=file_path,
            status="completed",
        )

        db.add(new_receipt)

        # Flush to get the Receipt PK before creating LineItems (FK dependency).
        await db.flush()

        line_items = [
            LineItem(
                receipt_id=new_receipt.id,
                name=item.name,
                price=item.price,
                category=item.category,
            )
            for item in extraction.items
        ]

        db.add_all(line_items)
        await db.commit()

        # Refresh to load the relationship back into the object.
        await db.refresh(new_receipt, attribute_names=["items"])

        logger.info(
            "receipt_saved",
            receipt_id=new_receipt.id,
            merchant=new_receipt.merchant_name,
        )
        return new_receipt

    except IntegrityError as e:
        await db.rollback()
        error_msg = str(e).lower()
        if "unique" in error_msg or "duplicate" in error_msg or "uq_receipt_duplicate" in error_msg:
            logger.info("duplicate_receipt_blocked_by_db", telegram_id=telegram_id)
            return None
        logger.error("receipt_integrity_error", error=str(e))
        raise
    except Exception as e:
        await db.rollback()
        logger.error("receipt_save_failed", error=str(e))
        raise


async def is_duplicate(
    db: AsyncSession, telegram_id: int | None, extraction: ReceiptExtractionSchema
) -> bool:
    # Without an extracted purchase date, SQL `date = NULL` cannot match saved rows
    # (which fall back to current UTC timestamp). Skip the pre-check cleanly.
    if extraction.date is None:
        return False

    stmt = select(Receipt).where(
        Receipt.telegram_id == telegram_id,
        Receipt.merchant_name == extraction.merchant_name,
        Receipt.total_amount == extraction.total_amount,
        Receipt.date == extraction.date,
    )
    result = await db.execute(stmt)
    return result.scalar_one_or_none() is not None