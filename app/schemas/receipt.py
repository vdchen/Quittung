from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    Field,
    WithJsonSchema,
    field_validator,
    model_validator,
)

from app.schemas.categories import (
     DEFAULT_DEDUCTION_BY_CATEGORY,
    IMPLIED_DEDUCTION_WHEN_FLAGGED,
    DeductionType,
    DocumentType,
    PaymentMethod,
    normalize_category_and_subcategory,
)

_TWO_PLACES = Decimal("0.01")


def _quantize_money(value: Decimal) -> Decimal:
    return value.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def _quantize_non_negative(value: Decimal) -> Decimal:
    q = _quantize_money(value)
    if q < Decimal("0.00"):
        raise ValueError("Amount cannot be negative")
    return q


def _validate_vat_rate(value: Decimal) -> Decimal:
    q = _quantize_money(value)
    if q < Decimal("0.00") or q > Decimal("100.00"):
        raise ValueError("VAT rate must be between 0 and 100")
    return q


# Emit clean JSON Schema 'number' for Gemini constrained decoding while validating as Decimal
MoneyDecimal = Annotated[
    Decimal,
    AfterValidator(_quantize_money),
    WithJsonSchema({"type": "number"}),
]
NonNegativeMoneyDecimal = Annotated[
    Decimal,
    AfterValidator(_quantize_non_negative),
    WithJsonSchema({"type": "number"}),
]
VatRateDecimal = Annotated[
    Decimal,
    AfterValidator(_validate_vat_rate),
    WithJsonSchema({"type": "number"}),
]


class VatBreakdownItemSchema(BaseModel):
    rate: VatRateDecimal = Field(
        description="VAT percentage rate printed on the receipt (e.g. 7.0, 19.0, 0.0)."
    )
    net_amount: MoneyDecimal = Field(
        description="Net amount before tax for this VAT bracket."
    )
    tax_amount: MoneyDecimal = Field(
        description="VAT/MwSt tax amount for this VAT bracket."
    )
    gross_amount: MoneyDecimal = Field(
        description="Gross amount (net + tax) for this VAT bracket."
    )


class LineItemSchema(BaseModel):
    name: str = Field(min_length=1, description="Exact name of the product or service")
    price: MoneyDecimal = Field(
        description="Total gross price for this line item (negative allowed for discounts/Pfand return)."
    )
    category: str = Field(
        description=(
            "Top-level category: Groceries, Restaurants, Office Supplies, Work Equipment, "
            "Software, Travel, Telecom, Education, Medical, Handwerker, or Other."
        )
    )
    subcategory: str | None = Field(
        default=None,
        description=(
            "Optional subcategory. For Groceries use: Bakery, Pantry, Meat, Vegetables, "
            "Fruits, Drinks, Snacks, Dairy, Household, Deposit, or Other."
        ),
    )
    vat_rate: VatRateDecimal | None = Field(
        default=None,
        description="Item VAT/MwSt percentage rate if identifiable (e.g. 7.0, 19.0, 0.0).",
    )
    is_tax_deductible: bool | None = Field(
        default=None,
        description="Whether this item is typically tax-deductible in Germany.",
    )
    deduction_type: DeductionType | None = Field(
        default=None,
        description="German tax deduction bucket (none, werbungskosten, betriebsausgaben, bewirtung_70, handwerker_20, medical, education).",
    )

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Line item name must not be blank")
        return cleaned

    @model_validator(mode="after")
    def _normalize_taxonomy_and_tax_flags(self) -> "LineItemSchema":
        top_cat, sub_cat = normalize_category_and_subcategory(self.category, self.subcategory)
        self.category = top_cat.value
        self.subcategory = sub_cat

        explicit_flag = self.is_tax_deductible
        explicit_type = self.deduction_type

        if explicit_flag is False:
            self.is_tax_deductible = False
            self.deduction_type = DeductionType.NONE
        elif explicit_type is not None and explicit_type != DeductionType.NONE:
            self.is_tax_deductible = True
            self.deduction_type = explicit_type
        elif explicit_flag is True:
            self.is_tax_deductible = True
            self.deduction_type = IMPLIED_DEDUCTION_WHEN_FLAGGED.get(
                top_cat, DeductionType.WERBUNGSKOSTEN
            )
        else:
            default_deduction = DEFAULT_DEDUCTION_BY_CATEGORY.get(top_cat, DeductionType.NONE)
            self.is_tax_deductible = default_deduction != DeductionType.NONE
            self.deduction_type = default_deduction

        return self


class ReceiptExtractionSchema(BaseModel):
    merchant_name: str | None = Field(
        default=None,
        description="Full legal name of the store or merchant. Null if unreadable.",
    )
    merchant_address: str | None = Field(
        default=None,
        description="Street, postal code, and city of the merchant if printed.",
    )
    merchant_vat_id: str | None = Field(
        default=None,
        description="Merchant VAT ID (USt-IdNr., e.g. DE123456789) or Steuernummer if printed.",
    )
    receipt_number: str | None = Field(
        default=None,
        description="Receipt, Bon, or Invoice number (Rechnungsnummer / Bon-Nr.).",
    )
    document_type: DocumentType = Field(
        default=DocumentType.RECEIPT,
        description="Type of document: receipt, invoice, bewirtung, fuel_receipt, or other.",
    )
    payment_method: PaymentMethod = Field(
        default=PaymentMethod.UNKNOWN,
        description="Payment method: cash, card, bank_transfer, paypal, or unknown.",
    )
    total_amount: NonNegativeMoneyDecimal = Field(
        description="Final gross total amount paid on the receipt."
    )
    total_net: MoneyDecimal | None = Field(
        default=None,
        description="Total net amount before VAT/MwSt if printed or derivable.",
    )
    total_tax: MoneyDecimal | None = Field(
        default=None,
        description="Total VAT/MwSt tax amount paid on the receipt if printed or derivable.",
    )
    tip_amount: NonNegativeMoneyDecimal | None = Field(
        default=None,
        description="Tip (Trinkgeld) amount if explicitly listed.",
    )
    currency: str = Field(
        default="EUR",
        min_length=3,
        max_length=3,
        description="3-letter ISO currency code, e.g., EUR, USD, UAH. Default to EUR if unsure.",
    )
    date: datetime | None = Field(
        default=None,
        description="Date of purchase (YYYY-MM-DD or ISO-8601).",
    )
    vat_breakdown: list[VatBreakdownItemSchema] = Field(
        default_factory=list,
        description="List of VAT/MwSt rate brackets printed on the receipt (e.g. 7% and 19%).",
    )
    items: list[LineItemSchema] = Field(
        default_factory=list,
        description="List of all purchased line items.",
    )

    @field_validator("currency")
    @classmethod
    def _uppercase_currency(cls, v: str) -> str:
        return v.strip().upper()

    @model_validator(mode="after")
    def _derive_totals_from_vat_breakdown(self) -> "ReceiptExtractionSchema":
        if self.vat_breakdown:
            if self.total_tax is None:
                self.total_tax = _quantize_money(
                    sum((b.tax_amount for b in self.vat_breakdown), Decimal("0.00"))
                )
            if self.total_net is None:
                self.total_net = _quantize_money(
                    sum((b.net_amount for b in self.vat_breakdown), Decimal("0.00"))
                )
        return self
