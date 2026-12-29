import asyncio
import os
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.models.receipt import Receipt
from app.models.user import User
from app.services.tax_service import build_tax_report_from_receipts


async def generate_expenses_report(
    db: AsyncSession,
    telegram_id: int | None,
    file_name: str | None = None,
    user_id: int | None = None,
) -> str | None:
    owner_tag = f"u{user_id}" if user_id is not None else f"tg{telegram_id}"
    if file_name is None:
        file_name = f"report_{owner_tag}_{uuid.uuid4().hex[:8]}.xlsx"

    user_obj: User | None = None
    if user_id is not None:
        user_obj = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        stmt = (
            select(Receipt)
            .where(Receipt.user_id == user_id)
            .options(selectinload(Receipt.items))
            .order_by(Receipt.date.desc())
        )
    elif telegram_id is not None:
        user_obj = (
            await db.execute(select(User).where(User.telegram_id == telegram_id))
        ).scalar_one_or_none()
        stmt = (
            select(Receipt)
            .where(Receipt.telegram_id == telegram_id)
            .options(selectinload(Receipt.items))
            .order_by(Receipt.date.desc())
        )
    else:
        stmt = select(Receipt).options(selectinload(Receipt.items)).order_by(Receipt.date.desc())

    result = await db.execute(stmt)
    receipts = list(result.scalars().all())

    if not receipts:
        return None

    flattened_data = []
    for r in receipts:
        for item in r.items:
            price_val = float(Decimal(str(item.price)))
            vat_rate_val = (
                float(Decimal(str(item.vat_rate))) if item.vat_rate is not None else None
            )
            tax_bucket = "Refundable (Tax-Deductible)" if item.is_tax_deductible else "Non-Refundable (Personal)"
            flattened_data.append(
                {
                    "Date": r.date.strftime("%Y-%m-%d") if r.date else "N/A",
                    "Merchant": r.merchant_name or "Unknown",
                    "Receipt No.": r.receipt_number or "",
                    "Payment Method": r.payment_method or "unknown",
                    "Item Name": item.name,
                    "Category": item.category or "Other",
                    "Subcategory": item.subcategory or "",
                    "Tax Bucket": tax_bucket,
                    "Deduction Type": item.deduction_type or "none",
                    "VAT Rate (%)": vat_rate_val,
                    "Price": price_val,
                    "Currency": r.currency or "EUR",
                }
            )

    if not flattened_data:
        return None

    df = pd.DataFrame(flattened_data)
    df["Date_Obj"] = pd.to_datetime(df["Date"], errors="coerce")
    df["Month_Year"] = df["Date_Obj"].dt.strftime("%b_%Y").fillna("Unknown_Date")

    global_summary_df = (
        df.groupby(["Tax Bucket", "Category", "Subcategory"], dropna=False)["Price"]
        .sum()
        .reset_index()
    )
    global_summary_df.columns = ["Tax Bucket", "Category", "Subcategory", "Total Spent"]

    # Build German Tax Summary sheet for the latest year present in receipts
    years = [r.date.year for r in receipts if r.date is not None]
    report_year = max(years) if years else datetime.now(UTC).year
    year_receipts = [r for r in receipts if r.date is not None and r.date.year == report_year]

    tax_profile = (
        "freelancer"
        if user_obj is not None and user_obj.tax_profile == "freelancer"
        else "employee"
    )
    tax_report = build_tax_report_from_receipts(
        receipts=year_receipts,
        year=report_year,
        tax_profile=tax_profile,
        annual_gross_income=user_obj.annual_gross_income if user_obj else None,
        custom_marginal_tax_rate=user_obj.custom_marginal_tax_rate if user_obj else None,
    )

    tax_rows = [
        {"Metric": "Tax Year", "Amount (EUR)": str(tax_report.year)},
        {"Metric": "Tax Profile", "Amount (EUR)": tax_report.tax_profile},
        {"Metric": "Effective Marginal Tax Rate (%)", "Amount (EUR)": float(tax_report.marginal_tax_rate_pct)},
        {"Metric": "Total Gross Spent (EUR)", "Amount (EUR)": float(tax_report.vat_summary.total_gross)},
        {"Metric": "Total Paid VAT / MwSt (EUR)", "Amount (EUR)": float(tax_report.vat_summary.total_vat_paid)},
        {"Metric": "Deductible Werbungskosten (Gross, EUR)", "Amount (EUR)": float(tax_report.werbungskosten_gross_total)},
        {"Metric": "Deductible Betriebsausgaben (Net, EUR)", "Amount (EUR)": float(tax_report.betriebsausgaben_net_total)},
        {"Metric": "Employee Pauschbetrag Applied (EUR)", "Amount (EUR)": float(tax_report.pauschbetrag_applied)},
        {"Metric": "Taxable Income Reduction (EUR)", "Amount (EUR)": float(tax_report.taxable_income_reduction)},
        {"Metric": "Estimated Income Tax Savings (EUR)", "Amount (EUR)": float(tax_report.income_tax_savings)},
        {"Metric": "Recoverable Vorsteuer (Freelancer, EUR)", "Amount (EUR)": float(tax_report.vorsteuer_recoverable)},
        {"Metric": "Handwerker 20% Tax Credit (EUR)", "Amount (EUR)": float(tax_report.handwerker_credit)},
        {"Metric": "Estimated Total Tax Refund (EUR)", "Amount (EUR)": float(tax_report.estimated_total_refund)},
    ]
    for vat_row in tax_report.vat_summary.by_rate:
        tax_rows.append(
            {
                "Metric": f"VAT Bracket {vat_row.label} — Tax Paid",
                "Amount (EUR)": float(vat_row.tax_amount),
            }
        )
    tax_summary_df = pd.DataFrame(tax_rows)

    output_path = os.path.join(settings.UPLOAD_DIR, file_name)

    def write_excel():
        with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
            clean_global_df = df.drop(columns=["Date_Obj", "Month_Year"])
            clean_global_df.to_excel(writer, sheet_name="All Items", index=False)
            global_summary_df.to_excel(writer, sheet_name="Global Analytics", index=False)
            tax_summary_df.to_excel(writer, sheet_name="Tax Summary", index=False)

            for month_year, group_df in df.groupby("Month_Year"):
                safe_sheet_name = str(month_year)[:31]
                month_clean_df = group_df.drop(columns=["Date_Obj", "Month_Year"])
                month_summary = (
                    group_df.groupby(["Tax Bucket", "Category"])["Price"]
                    .sum()
                    .reset_index()
                )
                month_summary.columns = ["Tax Bucket", "Category", "Total Spent"]

                month_clean_df.to_excel(writer, sheet_name=safe_sheet_name, index=False)
                start_col_for_analytics = len(month_clean_df.columns) + 2
                month_summary.to_excel(
                    writer,
                    sheet_name=safe_sheet_name,
                    startrow=0,
                    startcol=start_col_for_analytics,
                    index=False,
                )

    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, write_excel)

    return output_path