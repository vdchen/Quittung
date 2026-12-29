"""Canonical 2-level expense categories and German tax classification enums."""

from enum import StrEnum


class TopLevelCategory(StrEnum):
    GROCERIES = "Groceries"
    RESTAURANTS = "Restaurants"
    OFFICE_SUPPLIES = "Office Supplies"
    WORK_EQUIPMENT = "Work Equipment"
    SOFTWARE = "Software"
    TRAVEL = "Travel"
    TELECOM = "Telecom"
    EDUCATION = "Education"
    MEDICAL = "Medical"
    HANDWERKER = "Handwerker"
    OTHER = "Other"


class GrocerySubcategory(StrEnum):
    BAKERY = "Bakery"
    PANTRY = "Pantry"
    MEAT = "Meat"
    VEGETABLES = "Vegetables"
    FRUITS = "Fruits"
    DRINKS = "Drinks"
    SNACKS = "Snacks"
    DAIRY = "Dairy"
    HOUSEHOLD = "Household"
    DEPOSIT = "Deposit"
    OTHER = "Other"


class DeductionType(StrEnum):
    NONE = "none"
    WERBUNGSKOSTEN = "werbungskosten"
    BETRIEBSAUSGABEN = "betriebsausgaben"
    BEWIRTUNG_70 = "bewirtung_70"
    HANDWERKER_20 = "handwerker_20"
    MEDICAL = "medical"
    EDUCATION = "education"


class PaymentMethod(StrEnum):
    CASH = "cash"
    CARD = "card"
    BANK_TRANSFER = "bank_transfer"
    PAYPAL = "paypal"
    UNKNOWN = "unknown"


class DocumentType(StrEnum):
    RECEIPT = "receipt"
    INVOICE = "invoice"
    BEWIRTUNG = "bewirtung"
    FUEL_RECEIPT = "fuel_receipt"
    OTHER = "other"


# Lookup maps for case-insensitive normalization & legacy grocery migration
_TOP_LEVEL_BY_LOWER: dict[str, TopLevelCategory] = {
    c.value.lower(): c for c in TopLevelCategory
}

# Exclude "other" so standalone "Other" remains TopLevelCategory.OTHER
_GROCERY_SUB_BY_LOWER: dict[str, GrocerySubcategory] = {
    s.value.lower(): s for s in GrocerySubcategory if s != GrocerySubcategory.OTHER
}

DEFAULT_DEDUCTION_BY_CATEGORY: dict[TopLevelCategory, DeductionType] = {
    TopLevelCategory.OFFICE_SUPPLIES: DeductionType.WERBUNGSKOSTEN,
    TopLevelCategory.WORK_EQUIPMENT: DeductionType.WERBUNGSKOSTEN,
    TopLevelCategory.SOFTWARE: DeductionType.WERBUNGSKOSTEN,
    TopLevelCategory.EDUCATION: DeductionType.EDUCATION,
    TopLevelCategory.HANDWERKER: DeductionType.HANDWERKER_20,
}

IMPLIED_DEDUCTION_WHEN_FLAGGED: dict[TopLevelCategory, DeductionType] = {
    **DEFAULT_DEDUCTION_BY_CATEGORY,
    TopLevelCategory.RESTAURANTS: DeductionType.BEWIRTUNG_70,
    TopLevelCategory.MEDICAL: DeductionType.MEDICAL,
    TopLevelCategory.TRAVEL: DeductionType.WERBUNGSKOSTEN,
    TopLevelCategory.TELECOM: DeductionType.WERBUNGSKOSTEN,
    TopLevelCategory.OTHER: DeductionType.WERBUNGSKOSTEN,
    TopLevelCategory.GROCERIES: DeductionType.WERBUNGSKOSTEN,
}


def normalize_category_and_subcategory(
    raw_category: str,
    raw_subcategory: str | None = None,
) -> tuple[TopLevelCategory, str | None]:
    """
    Normalize a raw category (including legacy supermarket categories like 'Dairy'
    or 'Deposit') into a (TopLevelCategory, subcategory) pair.
    """
    cleaned = raw_category.strip()
    if not cleaned:
        raise ValueError("Category must not be empty")

    cleaned_sub = raw_subcategory.strip() if isinstance(raw_subcategory, str) and raw_subcategory.strip() else None
    lower = cleaned.lower()

    if lower in _TOP_LEVEL_BY_LOWER:
        top = _TOP_LEVEL_BY_LOWER[lower]
        if top == TopLevelCategory.GROCERIES and cleaned_sub:
            sub_match = _GROCERY_SUB_BY_LOWER.get(cleaned_sub.lower())
            if sub_match:
                cleaned_sub = sub_match.value
            elif cleaned_sub.lower() == "other":
                cleaned_sub = GrocerySubcategory.OTHER.value
        return top, cleaned_sub

    if lower in _GROCERY_SUB_BY_LOWER:
        sub = _GROCERY_SUB_BY_LOWER[lower]
        return TopLevelCategory.GROCERIES, cleaned_sub or sub.value

    # Fallback for unexpected AI or legacy labels: keep under Other + preserve label in subcategory
    return TopLevelCategory.OTHER, cleaned_sub or cleaned
