"""
German Tax Calculation Engine (MwSt + § 32a EStG Income Tax Refund Estimator).

Implements:
- Statutory § 32a EStG progressive tariff (2026 Grundtarif)
- Paid VAT (Mehrwertsteuer 7% / 19% / 0%) breakdown across receipts
- Employee (§ 9a EStG €1,230 Arbeitnehmer-Pauschbetrag) vs Freelancer (Betriebsausgaben + Vorsteuerabzug)
- 70% Business Meal (Bewirtungskosten § 4 Abs. 5 Nr. 2 EStG) deduction cap
- 20% Handwerkerleistungen / Haushaltsnahe Dienstleistungen (§ 35a EStG) direct credit with strict cash-payment exclusion
- €800.00 net GWG (Geringwertige Wirtschaftsgüter § 6 Abs. 2 EStG) depreciation hints
"""

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from sqlalchemy import extract, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.receipt import Receipt
from app.schemas.tax_analytics import (
    GwgItemHintSchema,
    NonEurCurrencySummarySchema,
    TaxReportSchema,
    VatRateSummarySchema,
    VatSummarySchema,
)

_CENT = Decimal("0.01")
EMPLOYEE_PAUSCHBETRAG = Decimal("1230.00")
GWG_NET_THRESHOLD = Decimal("800.00")
HANDWERKER_MAX_CREDIT = Decimal("1200.00")


def _q(val: Decimal) -> Decimal:
    return val.quantize(_CENT, rounding=ROUND_HALF_UP)


def compute_german_estg_32a_tax(zve: Decimal) -> Decimal:
    """
    Compute German annual income tax (Einkommensteuer Grundtarif) under § 32a EStG (2026 tariff).
    Per § 32a Abs. 1 EStG, taxable income is floored to full Euros and the resulting tax is floored to full Euros.
    """
    x = int(max(Decimal("0"), zve))
    if x <= 12_348:
        return Decimal("0.00")
    if x <= 17_799:
        y = (Decimal(x) - Decimal("12348")) / Decimal("10000")
        tax = (Decimal("914.51") * y + Decimal("1400")) * y
    elif x <= 69_878:
        z = (Decimal(x) - Decimal("17799")) / Decimal("10000")
        tax = (Decimal("173.10") * z + Decimal("2397")) * z + Decimal("1034.87")
    elif x <= 277_825:
        tax = Decimal("0.42") * Decimal(x) - Decimal("11135.63")
    else:
        tax = Decimal("0.45") * Decimal(x) - Decimal("19470.38")

    return Decimal(int(max(Decimal("0"), tax))).quantize(_CENT)


def estimate_marginal_rate_from_income(annual_gross_income: Decimal) -> Decimal:
    """Estimate marginal rate % at the given taxable/gross income using a €100 delta."""
    if annual_gross_income <= Decimal("12348"):
        return Decimal("0.00")
    base = compute_german_estg_32a_tax(annual_gross_income)
    plus = compute_german_estg_32a_tax(annual_gross_income + Decimal("100"))
    return _q(plus - base)


def _infer_item_vat_rate(item, receipt: Receipt) -> Decimal:
    if item.vat_rate is not None:
        return Decimal(str(item.vat_rate))
    if receipt.vat_breakdown and len(receipt.vat_breakdown) == 1:
        try:
            return Decimal(str(receipt.vat_breakdown[0].get("rate", "19.00")))
        except Exception:
            pass
    if item.category in ("Groceries",) and item.subcategory not in ("Drinks", "Household", "Deposit"):
        return Decimal("7.00")
    return Decimal("19.00")


def _split_gross_to_net_and_vat(gross: Decimal, vat_rate: Decimal) -> tuple[Decimal, Decimal]:
    if vat_rate <= Decimal("0.00"):
        return _q(gross), Decimal("0.00")
    divisor = Decimal("1.00") + (vat_rate / Decimal("100.00"))
    net = _q(gross / divisor)
    vat = _q(gross - net)
    return net, vat


def extract_receipt_vat_entries(receipt: Receipt) -> list[tuple[Decimal, Decimal, Decimal, Decimal]]:
    """
    Return list of (rate, net, tax, gross) tuples for a receipt, preferring printed
    vat_breakdown, falling back to line-item vat_rates, and finally receipt.total_tax.
    """
    if receipt.vat_breakdown:
        entries = []
        for row in receipt.vat_breakdown:
            rate = _q(Decimal(str(row.get("rate", "0"))))
            net = _q(Decimal(str(row.get("net_amount", "0"))))
            tax = _q(Decimal(str(row.get("tax_amount", "0"))))
            gross = _q(Decimal(str(row.get("gross_amount", net + tax))))
            entries.append((rate, net, tax, gross))
        return entries

    if receipt.items and any(i.vat_rate is not None for i in receipt.items):
        by_rate: dict[Decimal, list[Decimal]] = defaultdict(lambda: [Decimal("0"), Decimal("0"), Decimal("0")])
        for item in receipt.items:
            rate = _q(_infer_item_vat_rate(item, receipt))
            gross = _q(Decimal(str(item.price)))
            net, tax = _split_gross_to_net_and_vat(gross, rate)
            by_rate[rate][0] += net
            by_rate[rate][1] += tax
            by_rate[rate][2] += gross
        return [(r, _q(v[0]), _q(v[1]), _q(v[2])) for r, v in sorted(by_rate.items())]

    gross = _q(Decimal(str(receipt.total_amount)))
    if receipt.total_tax is not None:
        tax = _q(Decimal(str(receipt.total_tax)))
        net = (
            _q(Decimal(str(receipt.total_net)))
            if receipt.total_net is not None
            else _q(gross - tax)
        )
        return [(Decimal("-1.00"), net, tax, gross)]

    return []


async def calculate_tax_report(
    db: AsyncSession,
    year: int,
    tax_profile: Literal["employee", "freelancer"] = "employee",
    annual_gross_income: Decimal | None = None,
    custom_marginal_tax_rate: Decimal | None = None,
    user_id: int | None = None,
    telegram_id: int | None = None,
) -> TaxReportSchema:
    filters = [extract("year", Receipt.date) == year]
    if user_id is not None:
        filters.append(Receipt.user_id == user_id)
    elif telegram_id is not None:
        filters.append(Receipt.telegram_id == telegram_id)
    else:
        raise ValueError("Either user_id or telegram_id must be provided")

    receipts = (
        await db.execute(
            select(Receipt).where(*filters).options(selectinload(Receipt.items))
        )
    ).scalars().all()

    return build_tax_report_from_receipts(
        receipts=list(receipts),
        year=year,
        tax_profile=tax_profile,
        annual_gross_income=annual_gross_income,
        custom_marginal_tax_rate=custom_marginal_tax_rate,
    )


def build_tax_report_from_receipts(
    receipts: list[Receipt],
    year: int,
    tax_profile: Literal["employee", "freelancer"] = "employee",
    annual_gross_income: Decimal | None = None,
    custom_marginal_tax_rate: Decimal | None = None,
) -> TaxReportSchema:
    non_eur_map: dict[str, list] = defaultdict(lambda: [0, Decimal("0.00")])
    eur_receipts: list[Receipt] = []

    for r in receipts:
        curr = (r.currency or "EUR").upper()
        if curr != "EUR":
            non_eur_map[curr][0] += 1
            non_eur_map[curr][1] += _q(Decimal(str(r.total_amount)))
        else:
            eur_receipts.append(r)

    vat_buckets: dict[Decimal, list[Decimal]] = defaultdict(
        lambda: [Decimal("0.00"), Decimal("0.00"), Decimal("0.00")]
    )
    total_gross = Decimal("0.00")
    deductible_vat_paid = Decimal("0.00")

    werbungskosten_gross_total = Decimal("0.00")
    betriebsausgaben_net_total = Decimal("0.00")
    non_deductible_bewirtung_30 = Decimal("0.00")
    handwerker_eligible_gross = Decimal("0.00")
    handwerker_cash_disallowed = Decimal("0.00")

    gwg_items: list[GwgItemHintSchema] = []
    warnings: list[str] = []

    for r in eur_receipts:
        r_gross = _q(Decimal(str(r.total_amount)))
        total_gross += r_gross

        for rate, net, tax, gross in extract_receipt_vat_entries(r):
            vat_buckets[rate][0] += net
            vat_buckets[rate][1] += tax
            vat_buckets[rate][2] += gross

        is_cash = (r.payment_method or "").lower() == "cash"

        for item in r.items or []:
            item_gross = _q(Decimal(str(item.price)))
            if item_gross <= Decimal("0.00") or not item.is_tax_deductible:
                continue

            item_rate = _infer_item_vat_rate(item, r)
            item_net, item_vat = _split_gross_to_net_and_vat(item_gross, item_rate)
            dedtype = (item.deduction_type or "werbungskosten").lower()

            if dedtype == "handwerker_20":
                if is_cash:
                    handwerker_cash_disallowed += item_gross
                else:
                    handwerker_eligible_gross += item_gross
                continue

            # Recoverable VAT (Vorsteuer) for freelancers — 100% recoverable even on reasonable Bewirtung (§ 15 Abs. 1a UStG)
            deductible_vat_paid += item_vat

            if dedtype == "bewirtung_70":
                gross_70 = _q(item_gross * Decimal("0.70"))
                net_70 = _q(item_net * Decimal("0.70"))
                werbungskosten_gross_total += gross_70
                betriebsausgaben_net_total += net_70
                non_deductible_bewirtung_30 += _q(
                    (item_gross - gross_70) if tax_profile == "employee" else (item_net - net_70)
                )
            else:
                werbungskosten_gross_total += item_gross
                betriebsausgaben_net_total += item_net

            if item.category == "Work Equipment" and item_net > GWG_NET_THRESHOLD:
                gwg_items.append(
                    GwgItemHintSchema(
                        receipt_id=r.id,
                        item_name=item.name,
                        merchant_name=r.merchant_name,
                        net_amount=item_net,
                        gross_amount=item_gross,
                        note=(
                            f"Net price €{item_net} exceeds the €800.00 GWG limit (§ 6 Abs. 2 EStG). "
                            "Computer hardware/software can still be expensed in 1 year (BMF digital AfA); "
                            "other equipment (e.g. office furniture) depreciates over its AfA useful life."
                        ),
                    )
                )

    if handwerker_cash_disallowed > Decimal("0.00"):
        warnings.append(
            f"€{handwerker_cash_disallowed} in Handwerker expenses was paid in cash and is "
            "ineligible for the 20% § 35a EStG tax credit (bank transfer or card required)."
        )

    excluded_non_eur = [
        NonEurCurrencySummarySchema(
            currency=curr,
            receipt_count=vals[0],
            total_amount=_q(vals[1]),
        )
        for curr, vals in sorted(non_eur_map.items())
    ]
    if excluded_non_eur:
        currencies_str = ", ".join(f"{e.currency} ({e.total_amount})" for e in excluded_non_eur)
        warnings.append(
            f"Excluded non-EUR receipts from German EUR tax totals: {currencies_str}."
        )

    vat_by_rate: list[VatRateSummarySchema] = []
    total_vat_paid = Decimal("0.00")
    total_net_acc = Decimal("0.00")
    for rate in sorted(vat_buckets.keys(), reverse=True):
        net_v, tax_v, gross_v = (_q(vat_buckets[rate][0]), _q(vat_buckets[rate][1]), _q(vat_buckets[rate][2]))
        total_vat_paid += tax_v
        total_net_acc += net_v
        label = "Unspecified VAT" if rate < Decimal("0") else f"{rate:.0f}% MwSt"
        vat_by_rate.append(
            VatRateSummarySchema(
                rate=max(rate, Decimal("0.00")),
                label=label,
                net_amount=net_v,
                tax_amount=tax_v,
                gross_amount=gross_v,
            )
        )

    if total_net_acc == Decimal("0.00") and total_gross > Decimal("0.00"):
        total_net_acc = _q(total_gross - total_vat_paid)

    vat_summary = VatSummarySchema(
        total_gross=_q(total_gross),
        total_net=_q(total_net_acc),
        total_vat_paid=_q(total_vat_paid),
        deductible_vat_paid=_q(deductible_vat_paid),
        by_rate=vat_by_rate,
    )

    if tax_profile == "employee":
        pauschbetrag_applied = EMPLOYEE_PAUSCHBETRAG
        pauschbetrag_remaining = _q(max(Decimal("0.00"), EMPLOYEE_PAUSCHBETRAG - werbungskosten_gross_total))
        taxable_income_reduction = _q(max(Decimal("0.00"), werbungskosten_gross_total - EMPLOYEE_PAUSCHBETRAG))
        vorsteuer_recoverable = Decimal("0.00")
    else:
        pauschbetrag_applied = Decimal("0.00")
        pauschbetrag_remaining = Decimal("0.00")
        taxable_income_reduction = _q(betriebsausgaben_net_total)
        vorsteuer_recoverable = _q(deductible_vat_paid)

    if custom_marginal_tax_rate is not None:
        marginal_rate_pct = _q(Decimal(str(custom_marginal_tax_rate)))
        rate_source = "custom_rate"
        income_tax_savings = _q(taxable_income_reduction * marginal_rate_pct / Decimal("100.00"))
    elif annual_gross_income is not None:
        income_dec = _q(Decimal(str(annual_gross_income)))
        marginal_rate_pct = estimate_marginal_rate_from_income(income_dec)
        rate_source = "estg_32a_tariff"
        base_tax = compute_german_estg_32a_tax(income_dec)
        reduced_tax = compute_german_estg_32a_tax(max(Decimal("0.00"), income_dec - taxable_income_reduction))
        income_tax_savings = _q(base_tax - reduced_tax)
    else:
        marginal_rate_pct = Decimal("30.00")
        rate_source = "default_30pct"
        income_tax_savings = _q(taxable_income_reduction * Decimal("0.30"))

    handwerker_credit = min(
        HANDWERKER_MAX_CREDIT,
        _q(handwerker_eligible_gross * Decimal("0.20")),
    )

    estimated_total_refund = _q(income_tax_savings + vorsteuer_recoverable + handwerker_credit)

    return TaxReportSchema(
        year=year,
        tax_profile=tax_profile,
        marginal_tax_rate_pct=marginal_rate_pct,
        rate_source=rate_source,
        vat_summary=vat_summary,
        werbungskosten_gross_total=_q(werbungskosten_gross_total),
        betriebsausgaben_net_total=_q(betriebsausgaben_net_total),
        non_deductible_bewirtung_30=_q(non_deductible_bewirtung_30),
        pauschbetrag_applied=pauschbetrag_applied,
        pauschbetrag_remaining=pauschbetrag_remaining,
        taxable_income_reduction=taxable_income_reduction,
        income_tax_savings=income_tax_savings,
        vorsteuer_recoverable=vorsteuer_recoverable,
        handwerker_eligible_gross=_q(handwerker_eligible_gross),
        handwerker_credit=handwerker_credit,
        handwerker_cash_disallowed=_q(handwerker_cash_disallowed),
        estimated_total_refund=estimated_total_refund,
        gwg_items=gwg_items,
        excluded_non_eur=excluded_non_eur,
        warnings=warnings,
    )
