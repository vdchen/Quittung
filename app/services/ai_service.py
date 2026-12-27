import asyncio

from google import genai
from google.genai import types

from app.core.config import settings
from app.schemas.receipt import ReceiptExtractionSchema

EXTRACTION_PROMPT = (
    "Task: Act as a specialized German/EU receipt (Beleg / Rechnung) OCR and tax extraction engine. "
    "Analyze the provided image or PDF and return a strict JSON object matching the response schema.\n"
    "Extraction Rules:\n"
    "1. Merchant & Beleg Metadata:\n"
    "   - merchant_name: Full legal name of the store or vendor.\n"
    "   - merchant_address: Street, postal code, and city if printed.\n"
    "   - merchant_vat_id: USt-IdNr. (e.g. DE123456789) or Steuernummer if printed.\n"
    "   - receipt_number: Invoice/Bon number (Rechnungsnummer / Bon-Nr.).\n"
    "   - document_type: One of [receipt, invoice, bewirtung, fuel_receipt, other].\n"
    "   - payment_method: One of [cash, card, bank_transfer, paypal, unknown] (e.g. EC/Kartenzahlung/Visa -> card, Bar -> cash).\n"
    "2. Monetary & VAT/MwSt Breakdown:\n"
    "   - date: Purchase date in YYYY-MM-DD format.\n"
    "   - currency: 3-letter ISO currency code (e.g. EUR, USD, UAH; default EUR).\n"
    "   - total_amount: Final gross total paid.\n"
    "   - total_net & total_tax: Net and total VAT/MwSt amounts if printed.\n"
    "   - tip_amount: Tip (Trinkgeld) if explicitly listed.\n"
    "   - vat_breakdown: Extract each printed MwSt/USt table row (e.g. 7% and 19% in Germany) with rate, net_amount, tax_amount, gross_amount.\n"
    "3. Two-Level Categorized Line Items:\n"
    "   - Top-level category MUST be one of: "
    "[Groceries, Restaurants, Office Supplies, Work Equipment, Software, Travel, Telecom, Education, Medical, Handwerker, Other].\n"
    "   - When category is 'Groceries', set subcategory to one of: "
    "[Bakery, Pantry, Meat, Vegetables, Fruits, Drinks, Snacks, Dairy, Household, Deposit, Other]. "
    "If an item is 'Pfand' or a bottle return, use category='Groceries' and subcategory='Deposit'.\n"
    "   - Extract per-item vat_rate (e.g. 7.0 or 19.0 based on receipt tax code A/B) if identifiable.\n"
    "   - Set is_tax_deductible and deduction_type ([none, werbungskosten, betriebsausgaben, bewirtung_70, handwerker_20, medical, education]): "
    "everyday Groceries & personal dining are false/'none'; Office Supplies, Work Equipment, Software are true/'werbungskosten'; "
    "business hospitality (Bewirtungsbeleg) is true/'bewirtung_70'; skilled home/repair labor is true/'handwerker_20'.\n"
    "Output Format: Strict JSON only."
)


def _get_genai_client() -> genai.Client:
    """Return a configured Gemini client. Raises clearly if the key is missing."""
    if not settings.GOOGLE_API_KEY:
        raise ValueError("GOOGLE_API_KEY is not configured")
    return genai.Client(api_key=settings.GOOGLE_API_KEY)


async def process_receipt_image(
    file_bytes: bytes, mime_type: str = "image/jpeg"
) -> ReceiptExtractionSchema:
    """
    Send the receipt bytes to Gemini and return a structured extraction.

    The underlying SDK call is synchronous, so it is executed in a thread-pool
    executor to avoid blocking the async event loop.
    """
    if mime_type not in settings.SUPPORTED_MIME_TYPES:
        raise ValueError(f"Unsupported file format: {mime_type}")

    client = _get_genai_client()

    def _call_gemini() -> ReceiptExtractionSchema:
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=[
                types.Content(
                    role="user",
                    parts=[
                        types.Part.from_text(text=EXTRACTION_PROMPT),
                        types.Part.from_bytes(data=file_bytes, mime_type=mime_type),
                    ],
                )
            ],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=ReceiptExtractionSchema,
                temperature=0,
            ),
        )
        return ReceiptExtractionSchema.model_validate(response.parsed)

    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _call_gemini)
