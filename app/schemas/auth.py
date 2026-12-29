from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.schemas.receipt import NonNegativeMoneyDecimal, VatRateDecimal


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=255)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserReadSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    full_name: str | None = None
    telegram_id: int | None = None
    tax_profile: str = "employee"
    annual_gross_income: Decimal | None = None
    custom_marginal_tax_rate: Decimal | None = None
    created_at: datetime


class UserUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, max_length=255)
    tax_profile: Literal["employee", "freelancer"] | None = None
    annual_gross_income: NonNegativeMoneyDecimal | None = None
    custom_marginal_tax_rate: VatRateDecimal | None = None


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserReadSchema


class TelegramLinkCodeResponse(BaseModel):
    code: str
    expires_at: datetime
    bot_command: str
