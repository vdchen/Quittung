import os
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.categories import DeductionType, DocumentType, PaymentMethod
from app.schemas.receipt import (
    LineItemSchema,
    MoneyDecimal,
    NonNegativeMoneyDecimal,
    VatBreakdownItemSchema,
    VatRateDecimal,
)


class LineItemReadSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    receipt_id: int
    name: str
    price: Decimal
    category: str | None = None
    subcategory: str | None = None
    vat_rate: Decimal | None = None
    is_tax_deductible: bool = False
    deduction_type: str = "none"


class ReceiptReadSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int | None = None
    telegram_id: int | None = None
    merchant_name: str | None = None
    merchant_address: str | None = None
    merchant_vat_id: str | None = None
    receipt_number: str | None = None
    document_type: str = "receipt"
    payment_method: str = "unknown"
    total_amount: Decimal
    total_net: Decimal | None = None
    total_tax: Decimal | None = None
    tip_amount: Decimal | None = None
    vat_breakdown: list[dict] = Field(default_factory=list)
    currency: str = "EUR"
    date: datetime | None = None
    status: str = "completed"
    notes: str | None = None
    has_file_available: bool = False
    needs_beleg_retention_hint: bool = False
    items: list[LineItemReadSchema] = Field(default_factory=list)


def compute_beleg_retention_hint(
    total_amount: Decimal,
    document_type: str | None,
    items: list,
) -> bool:
    """
    Flag receipts where German Finanzamt Belegvorhaltepflicht is critical:
    - Any deductible receipt >= €250 gross (exceeds Kleinbetragsrechnung § 33 UStDV)
    - Business hospitality (Bewirtungsbeleg 70%) or Handwerker (§ 35a EStG)
    - Deductible work equipment exceeding GWG €800 net (~€952 gross)
    """
    deductible_items = [i for i in items if getattr(i, "is_tax_deductible", False)]
    if not deductible_items and document_type != "bewirtung":
        return False

    if document_type == "bewirtung" or Decimal(str(total_amount)) >= Decimal("250.00"):
        return True

    return any(
        getattr(i, "deduction_type", "none") in ("bewirtung_70", "handwerker_20")
        or Decimal(str(getattr(i, "price", 0))) >= Decimal("250.00")
        for i in deductible_items
    )


def serialize_receipt(receipt) -> ReceiptReadSchema:
    has_file = bool(receipt.file_path and os.path.exists(receipt.file_path))
    needs_hint = compute_beleg_retention_hint(
        total_amount=Decimal(str(receipt.total_amount)),
        document_type=receipt.document_type,
        items=receipt.items or [],
    )
    return ReceiptReadSchema(
        id=receipt.id,
        user_id=receipt.user_id,
        telegram_id=receipt.telegram_id,
        merchant_name=receipt.merchant_name,
        merchant_address=receipt.merchant_address,
        merchant_vat_id=receipt.merchant_vat_id,
        receipt_number=receipt.receipt_number,
        document_type=receipt.document_type or "receipt",
        payment_method=receipt.payment_method or "unknown",
        total_amount=receipt.total_amount,
        total_net=receipt.total_net,
        total_tax=receipt.total_tax,
        tip_amount=receipt.tip_amount,
        vat_breakdown=receipt.vat_breakdown or [],
        currency=receipt.currency or "EUR",
        date=receipt.date,
        status=receipt.status or "completed",
        notes=receipt.notes,
        has_file_available=has_file,
        needs_beleg_retention_hint=needs_hint,
        items=[LineItemReadSchema.model_validate(item) for item in (receipt.items or [])],
    )


class ReceiptCreateRequest(BaseModel):
    merchant_name: str | None = None
    merchant_address: str | None = None
    merchant_vat_id: str | None = None
    receipt_number: str | None = None
    document_type: DocumentType = DocumentType.RECEIPT
    payment_method: PaymentMethod = PaymentMethod.UNKNOWN
    total_amount: NonNegativeMoneyDecimal
    total_net: MoneyDecimal | None = None
    total_tax: MoneyDecimal | None = None
    tip_amount: NonNegativeMoneyDecimal | None = None
    vat_breakdown: list[VatBreakdownItemSchema] = Field(default_factory=list)
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    date: datetime | None = None
    notes: str | None = None
    items: list[LineItemSchema] = Field(default_factory=list)


class ReceiptUpdateRequest(BaseModel):
    merchant_name: str | None = None
    merchant_address: str | None = None
    merchant_vat_id: str | None = None
    receipt_number: str | None = None
    document_type: DocumentType | None = None
    payment_method: PaymentMethod | None = None
    total_amount: NonNegativeMoneyDecimal | None = None
    total_net: MoneyDecimal | None = None
    total_tax: MoneyDecimal | None = None
    tip_amount: NonNegativeMoneyDecimal | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    date: datetime | None = None
    notes: str | None = None


class LineItemUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    price: MoneyDecimal | None = None
    category: str | None = None
    subcategory: str | None = None
    vat_rate: VatRateDecimal | None = None
    is_tax_deductible: bool | None = None
    deduction_type: DeductionType | None = None
    recalculate_total: bool = True


class PaginatedReceiptsResponse(BaseModel):
    items: list[ReceiptReadSchema]
    total: int
    page: int
    page_size: int
