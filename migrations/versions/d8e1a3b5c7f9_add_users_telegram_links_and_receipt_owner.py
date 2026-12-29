"""add users, telegram_link_codes, and receipt user_id ownership

Revision ID: d8e1a3b5c7f9
Revises: c4d9f1a2b3e5
Create Date: 2026-12-27 03:56:30.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d8e1a3b5c7f9"
down_revision: str | None = "c4d9f1a2b3e5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("hashed_password", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=255), nullable=True),
        sa.Column("telegram_id", sa.BigInteger(), nullable=True),
        sa.Column("tax_profile", sa.String(length=32), server_default="employee", nullable=False),
        sa.Column("annual_gross_income", sa.Numeric(12, 2), nullable=True),
        sa.Column("custom_marginal_tax_rate", sa.Numeric(5, 2), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_users_id", "users", ["id"], unique=False)
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_index("ix_users_telegram_id", "users", ["telegram_id"], unique=True)

    op.create_table(
        "telegram_link_codes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(length=16), nullable=False),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_telegram_link_codes_id", "telegram_link_codes", ["id"], unique=False)
    op.create_index("ix_telegram_link_codes_code", "telegram_link_codes", ["code"], unique=True)
    op.create_index("ix_telegram_link_codes_user_id", "telegram_link_codes", ["user_id"], unique=False)

    op.add_column("receipts", sa.Column("user_id", sa.Integer(), nullable=True))
    op.create_index("ix_receipts_user_id", "receipts", ["user_id"], unique=False)
    op.create_foreign_key(
        "fk_receipts_user_id_users",
        "receipts",
        "users",
        ["user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_unique_constraint(
        "uq_user_receipt_duplicate",
        "receipts",
        ["user_id", "merchant_name", "total_amount", "date"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_user_receipt_duplicate", "receipts", type_="unique")
    op.drop_constraint("fk_receipts_user_id_users", "receipts", type_="foreignkey")
    op.drop_index("ix_receipts_user_id", table_name="receipts")
    op.drop_column("receipts", "user_id")

    op.drop_index("ix_telegram_link_codes_user_id", table_name="telegram_link_codes")
    op.drop_index("ix_telegram_link_codes_code", table_name="telegram_link_codes")
    op.drop_index("ix_telegram_link_codes_id", table_name="telegram_link_codes")
    op.drop_table("telegram_link_codes")

    op.drop_index("ix_users_telegram_id", table_name="users")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_index("ix_users_id", table_name="users")
    op.drop_table("users")
