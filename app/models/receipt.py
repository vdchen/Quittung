from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import relationship

from app.db.base import Base


class Receipt(Base):
    __tablename__ = "receipts"

    __table_args__ = (
        UniqueConstraint(
            "telegram_id",
            "merchant_name",
            "total_amount",
            "date",
            name="uq_receipt_duplicate",
        ),
        UniqueConstraint(
            "user_id",
            "merchant_name",
            "total_amount",
            "date",
            name="uq_user_receipt_duplicate",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    telegram_id = Column(BigInteger, index=True, nullable=True)

    # Core merchant & German Beleg compliance metadata
    merchant_name = Column(String, nullable=True)
    merchant_address = Column(String, nullable=True)
    merchant_vat_id = Column(String, nullable=True)
    receipt_number = Column(String, nullable=True)
    document_type = Column(String, nullable=False, default="receipt", server_default="receipt")
    payment_method = Column(String, nullable=False, default="unknown", server_default="unknown")

    # Exact monetary totals (Numeric(12, 2) prevents IEEE-754 floating-point drift)
    total_amount = Column(Numeric(12, 2), nullable=False)
    total_net = Column(Numeric(12, 2), nullable=True)
    total_tax = Column(Numeric(12, 2), nullable=True)
    tip_amount = Column(Numeric(12, 2), nullable=True)
    vat_breakdown = Column(JSON, nullable=False, default=list)

    currency = Column(String(3), nullable=False, default="EUR", server_default="EUR")
    date = Column(DateTime(timezone=True), server_default=func.now())
    status = Column(String, default="completed")  # pending, completed, failed
    file_path = Column(String, nullable=True)
    notes = Column(Text, nullable=True)
    updated_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    owner = relationship("User", back_populates="receipts")
    items = relationship(
        "LineItem",
        back_populates="receipt",
        cascade="all, delete-orphan",
        order_by="LineItem.id",
    )


class LineItem(Base):
    __tablename__ = "line_items"

    id = Column(Integer, primary_key=True, index=True)
    receipt_id = Column(Integer, ForeignKey("receipts.id", ondelete="CASCADE"), index=True)
    name = Column(String, nullable=False)
    price = Column(Numeric(12, 2), nullable=False)
    category = Column(String, nullable=True, index=True)
    subcategory = Column(String, nullable=True)
    vat_rate = Column(Numeric(5, 2), nullable=True)
    is_tax_deductible = Column(Boolean, nullable=False, default=False, server_default="false")
    deduction_type = Column(String, nullable=False, default="none", server_default="none")

    receipt = relationship("Receipt", back_populates="items")
