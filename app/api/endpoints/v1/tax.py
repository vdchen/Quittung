from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.tax_analytics import TaxReportSchema, TaxSimulationRequest
from app.services.tax_service import calculate_tax_report

router = APIRouter(prefix="/tax", tags=["Tax Calculator"])


@router.get("/summary", response_model=TaxReportSchema)
async def read_tax_summary(
    year: int = Query(default_factory=lambda: datetime.now(UTC).year, ge=2000, le=2100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    profile = "freelancer" if current_user.tax_profile == "freelancer" else "employee"
    return await calculate_tax_report(
        db=db,
        year=year,
        tax_profile=profile,
        annual_gross_income=current_user.annual_gross_income,
        custom_marginal_tax_rate=current_user.custom_marginal_tax_rate,
        user_id=current_user.id,
    )


@router.post("/simulate", response_model=TaxReportSchema)
async def simulate_tax_report(
    payload: TaxSimulationRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await calculate_tax_report(
        db=db,
        year=payload.year,
        tax_profile=payload.tax_profile,
        annual_gross_income=payload.annual_gross_income,
        custom_marginal_tax_rate=payload.custom_marginal_tax_rate,
        user_id=current_user.id,
    )
