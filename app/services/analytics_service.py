from collections import defaultdict
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import extract, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.receipt import Receipt
from app.schemas.tax_analytics import (
    AnalyticsSummarySchema,
    CategoryBreakdownSchema,
    MerchantSummarySchema,
    MonthlyTrendPointSchema,
    NonEurCurrencySummarySchema,
    SubcategoryBreakdownSchema,
)
from app.services.tax_service import extract_receipt_vat_entries

_CENT = Decimal("0.01")


def _q(val: Decimal) -> Decimal:
    return val.quantize(_CENT, rounding=ROUND_HALF_UP)


async def get_user_analytics_summary(
    db: AsyncSession,
    user_id: int,
    year: int | None = None,
) -> AnalyticsSummarySchema:
    filters = [Receipt.user_id == user_id]
    if year is not None:
        filters.append(extract("year", Receipt.date) == year)

    receipts = (
        await db.execute(
            select(Receipt)
            .where(*filters)
            .options(selectinload(Receipt.items))
            .order_by(Receipt.date.asc())
        )
    ).scalars().all()

    total_spent = Decimal("0.00")
    total_vat_paid = Decimal("0.00")
    deductible_spent = Decimal("0.00")
    non_deductible_spent = Decimal("0.00")
    eur_receipt_count = 0

    monthly_map: dict[str, dict[str, Decimal]] = defaultdict(
        lambda: {
            "total_spent": Decimal("0.00"),
            "deductible_spent": Decimal("0.00"),
            "non_deductible_spent": Decimal("0.00"),
            "vat_paid": Decimal("0.00"),
        }
    )

    cat_map: dict[str, dict] = defaultdict(
        lambda: {
            "total_spent": Decimal("0.00"),
            "deductible_spent": Decimal("0.00"),
            "non_deductible_spent": Decimal("0.00"),
            "item_count": 0,
            "subcategories": defaultdict(lambda: [Decimal("0.00"), 0]),
        }
    )

    merchant_map: dict[str, list] = defaultdict(lambda: [Decimal("0.00"), 0])
    non_eur_map: dict[str, list] = defaultdict(lambda: [0, Decimal("0.00")])

    for r in receipts:
        curr = (r.currency or "EUR").upper()
        r_total = _q(Decimal(str(r.total_amount)))
        if curr != "EUR":
            non_eur_map[curr][0] += 1
            non_eur_map[curr][1] += r_total
            continue

        eur_receipt_count += 1
        total_spent += r_total

        vat_entries = extract_receipt_vat_entries(r)
        r_vat = sum((t[2] for t in vat_entries), Decimal("0.00"))
        total_vat_paid += r_vat

        month_key = r.date.strftime("%Y-%m") if r.date else "Unknown"
        monthly_map[month_key]["total_spent"] += r_total
        monthly_map[month_key]["vat_paid"] += r_vat

        merchant_label = (r.merchant_name or "Unknown Merchant").strip()
        merchant_map[merchant_label][0] += r_total
        merchant_map[merchant_label][1] += 1

        if r.items:
            for item in r.items:
                price = _q(Decimal(str(item.price)))
                cat_name = item.category or "Other"
                c_entry = cat_map[cat_name]
                c_entry["total_spent"] += price
                c_entry["item_count"] += 1
                if item.is_tax_deductible:
                    deductible_spent += price
                    c_entry["deductible_spent"] += price
                    monthly_map[month_key]["deductible_spent"] += price
                else:
                    non_deductible_spent += price
                    c_entry["non_deductible_spent"] += price
                    monthly_map[month_key]["non_deductible_spent"] += price

                if item.subcategory:
                    c_entry["subcategories"][item.subcategory][0] += price
                    c_entry["subcategories"][item.subcategory][1] += 1
        else:
            non_deductible_spent += r_total
            monthly_map[month_key]["non_deductible_spent"] += r_total

    monthly_trend: list[MonthlyTrendPointSchema] = []
    for m_key in sorted(monthly_map.keys()):
        vals = monthly_map[m_key]
        if m_key != "Unknown":
            dt = datetime.strptime(m_key, "%Y-%m")
            label = dt.strftime("%b %Y")
        else:
            label = "Unknown"
        monthly_trend.append(
            MonthlyTrendPointSchema(
                month=m_key,
                label=label,
                total_spent=_q(vals["total_spent"]),
                deductible_spent=_q(vals["deductible_spent"]),
                non_deductible_spent=_q(vals["non_deductible_spent"]),
                vat_paid=_q(vals["vat_paid"]),
            )
        )

    by_category: list[CategoryBreakdownSchema] = []
    for cat_name, c_vals in sorted(
        cat_map.items(), key=lambda kv: kv[1]["total_spent"], reverse=True
    ):
        subs = [
            SubcategoryBreakdownSchema(
                subcategory=sub_name,
                total_spent=_q(sub_vals[0]),
                item_count=sub_vals[1],
            )
            for sub_name, sub_vals in sorted(
                c_vals["subcategories"].items(),
                key=lambda kv: kv[1][0],
                reverse=True,
            )
        ]
        by_category.append(
            CategoryBreakdownSchema(
                category=cat_name,
                total_spent=_q(c_vals["total_spent"]),
                deductible_spent=_q(c_vals["deductible_spent"]),
                non_deductible_spent=_q(c_vals["non_deductible_spent"]),
                item_count=c_vals["item_count"],
                subcategories=subs,
            )
        )

    top_merchants = [
        MerchantSummarySchema(
            merchant_name=m_name,
            total_spent=_q(m_vals[0]),
            receipt_count=m_vals[1],
        )
        for m_name, m_vals in sorted(
            merchant_map.items(), key=lambda kv: kv[1][0], reverse=True
        )[:10]
    ]

    non_eur_totals = [
        NonEurCurrencySummarySchema(
            currency=curr,
            receipt_count=vals[0],
            total_amount=_q(vals[1]),
        )
        for curr, vals in sorted(non_eur_map.items())
    ]

    return AnalyticsSummarySchema(
        year=year,
        receipt_count=eur_receipt_count,
        total_spent=_q(total_spent),
        total_vat_paid=_q(total_vat_paid),
        deductible_spent=_q(deductible_spent),
        non_deductible_spent=_q(non_deductible_spent),
        monthly_trend=monthly_trend,
        by_category=by_category,
        top_merchants=top_merchants,
        non_eur_totals=non_eur_totals,
    )
