from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.receipt import NonNegativeMoneyDecimal, VatRateDecimal


class VatRateSummarySchema(BaseModel):
    rate: Decimal
    label: str
    net_amount: Decimal
    tax_amount: Decimal
    gross_amount: Decimal


class VatSummarySchema(BaseModel):
    total_gross: Decimal
    total_net: Decimal
    total_vat_paid: Decimal
    deductible_vat_paid: Decimal
    by_rate: list[VatRateSummarySchema] = Field(default_factory=list)


class GwgItemHintSchema(BaseModel):
    receipt_id: int
    item_name: str
    merchant_name: str | None = None
    net_amount: Decimal
    gross_amount: Decimal
    note: str


class NonEurCurrencySummarySchema(BaseModel):
    currency: str
    receipt_count: int
    total_amount: Decimal


class TaxReportSchema(BaseModel):
    year: int
    tax_profile: Literal["employee", "freelancer"]
    marginal_tax_rate_pct: Decimal
    rate_source: str

    vat_summary: VatSummarySchema

    werbungskosten_gross_total: Decimal
    betriebsausgaben_net_total: Decimal
    non_deductible_bewirtung_30: Decimal

    pauschbetrag_applied: Decimal
    pauschbetrag_remaining: Decimal
    taxable_income_reduction: Decimal

    income_tax_savings: Decimal
    vorsteuer_recoverable: Decimal
    handwerker_eligible_gross: Decimal
    handwerker_credit: Decimal
    handwerker_cash_disallowed: Decimal

    estimated_total_refund: Decimal
    gwg_items: list[GwgItemHintSchema] = Field(default_factory=list)
    excluded_non_eur: list[NonEurCurrencySummarySchema] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class TaxSimulationRequest(BaseModel):
    year: int = Field(ge=2000, le=2100)
    tax_profile: Literal["employee", "freelancer"] = "employee"
    annual_gross_income: NonNegativeMoneyDecimal | None = None
    custom_marginal_tax_rate: VatRateDecimal | None = None


class MonthlyTrendPointSchema(BaseModel):
    month: str
    label: str
    total_spent: Decimal
    deductible_spent: Decimal
    non_deductible_spent: Decimal
    vat_paid: Decimal


class SubcategoryBreakdownSchema(BaseModel):
    subcategory: str
    total_spent: Decimal
    item_count: int


class CategoryBreakdownSchema(BaseModel):
    category: str
    total_spent: Decimal
    deductible_spent: Decimal
    non_deductible_spent: Decimal
    item_count: int
    subcategories: list[SubcategoryBreakdownSchema] = Field(default_factory=list)


class MerchantSummarySchema(BaseModel):
    merchant_name: str
    total_spent: Decimal
    receipt_count: int


class AnalyticsSummarySchema(BaseModel):
    year: int | None = None
    receipt_count: int
    total_spent: Decimal
    total_vat_paid: Decimal
    deductible_spent: Decimal
    non_deductible_spent: Decimal
    monthly_trend: list[MonthlyTrendPointSchema] = Field(default_factory=list)
    by_category: list[CategoryBreakdownSchema] = Field(default_factory=list)
    top_merchants: list[MerchantSummarySchema] = Field(default_factory=list)
    non_eur_totals: list[NonEurCurrencySummarySchema] = Field(default_factory=list)
