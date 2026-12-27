"""add German Beleg tax fields, 2-level categories, and Numeric(12, 2) money

Revision ID: c4d9f1a2b3e5
Revises: a86e588842e9
Create Date: 2026-12-27 03:52:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4d9f1a2b3e5"
down_revision: str | None = "a86e588842e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LEGACY_GROCERY_CATEGORIES = (
    "Bakery",
    "Pantry",
    "Meat",
    "Vegetables",
    "Fruits",
    "Drinks",
    "Snacks",
    "Dairy",
    "Household",
    "Deposit",
)


def upgrade() -> None:
    # 1. Expand receipts table and upgrade total_amount to Numeric(12, 2)
    op.alter_column(
        "receipts",
        "total_amount",
        existing_type=sa.Float(),
        type_=sa.Numeric(12, 2),
        existing_nullable=False,
        postgresql_using="ROUND(total_amount::numeric, 2)",
    )
    op.add_column("receipts", sa.Column("merchant_address", sa.String(), nullable=True))
    op.add_column("receipts", sa.Column("merchant_vat_id", sa.String(), nullable=True))
    op.add_column("receipts", sa.Column("receipt_number", sa.String(), nullable=True))
    op.add_column(
        "receipts",
        sa.Column("document_type", sa.String(), server_default="receipt", nullable=False),
    )
    op.add_column(
        "receipts",
        sa.Column("payment_method", sa.String(), server_default="unknown", nullable=False),
    )
    op.add_column("receipts", sa.Column("total_net", sa.Numeric(12, 2), nullable=True))
    op.add_column("receipts", sa.Column("total_tax", sa.Numeric(12, 2), nullable=True))
    op.add_column("receipts", sa.Column("tip_amount", sa.Numeric(12, 2), nullable=True))
    op.add_column(
        "receipts",
        sa.Column("vat_breakdown", sa.JSON(), server_default="[]", nullable=False),
    )
    op.add_column("receipts", sa.Column("notes", sa.Text(), nullable=True))
    op.add_column(
        "receipts",
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    # 2. Expand line_items table and upgrade price to Numeric(12, 2)
    op.alter_column(
        "line_items",
        "price",
        existing_type=sa.Float(),
        type_=sa.Numeric(12, 2),
        existing_nullable=False,
        postgresql_using="ROUND(price::numeric, 2)",
    )
    op.add_column("line_items", sa.Column("subcategory", sa.String(), nullable=True))
    op.add_column("line_items", sa.Column("vat_rate", sa.Numeric(5, 2), nullable=True))
    op.add_column(
        "line_items",
        sa.Column("is_tax_deductible", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column(
        "line_items",
        sa.Column("deduction_type", sa.String(), server_default="none", nullable=False),
    )
    op.create_index("ix_line_items_category", "line_items", ["category"], unique=False)
    op.create_index("ix_line_items_receipt_id", "line_items", ["receipt_id"], unique=False)

    # 3. Backfill legacy flat supermarket categories into 2-level Groceries taxonomy
    placeholders = ", ".join(f"'{c}'" for c in _LEGACY_GROCERY_CATEGORIES)
    op.execute(
        f"UPDATE line_items SET subcategory = category, category = 'Groceries' "
        f"WHERE category IN ({placeholders}) AND subcategory IS NULL"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE line_items SET category = subcategory, subcategory = NULL "
        "WHERE category = 'Groceries' AND subcategory IS NOT NULL"
    )
    op.drop_index("ix_line_items_receipt_id", table_name="line_items")
    op.drop_index("ix_line_items_category", table_name="line_items")
    op.drop_column("line_items", "deduction_type")
    op.drop_column("line_items", "is_tax_deductible")
    op.drop_column("line_items", "vat_rate")
    op.drop_column("line_items", "subcategory")
    op.alter_column(
        "line_items",
        "price",
        existing_type=sa.Numeric(12, 2),
        type_=sa.Float(),
        existing_nullable=False,
    )

    op.drop_column("receipts", "updated_at")
    op.drop_column("receipts", "notes")
    op.drop_column("receipts", "vat_breakdown")
    op.drop_column("receipts", "tip_amount")
    op.drop_column("receipts", "total_tax")
    op.drop_column("receipts", "total_net")
    op.drop_column("receipts", "payment_method")
    op.drop_column("receipts", "document_type")
    op.drop_column("receipts", "receipt_number")
    op.drop_column("receipts", "merchant_vat_id")
    op.drop_column("receipts", "merchant_address")
    op.alter_column(
        "receipts",
        "total_amount",
        existing_type=sa.Numeric(12, 2),
        type_=sa.Float(),
        existing_nullable=False,
    )
