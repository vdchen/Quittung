export type TaxProfile = "employee" | "freelancer";

export type TopLevelCategory =
  | "Groceries"
  | "Restaurants"
  | "Office Supplies"
  | "Work Equipment"
  | "Software"
  | "Travel"
  | "Telecom"
  | "Education"
  | "Medical"
  | "Handwerker"
  | "Other";

export const TOP_LEVEL_CATEGORIES: TopLevelCategory[] = [
  "Groceries",
  "Restaurants",
  "Office Supplies",
  "Work Equipment",
  "Software",
  "Travel",
  "Telecom",
  "Education",
  "Medical",
  "Handwerker",
  "Other",
];

export const GROCERY_SUBCATEGORIES = [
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
  "Other",
] as const;

export const DEDUCTION_TYPES = [
  { value: "none", label: "Non-deductible (Personal)" },
  { value: "werbungskosten", label: "Werbungskosten (Employee)" },
  { value: "betriebsausgaben", label: "Betriebsausgaben (Freelancer)" },
  { value: "bewirtung_70", label: "Bewirtung 70% (Business Meal)" },
  { value: "handwerker_20", label: "Handwerker 20% (§ 35a EStG)" },
  { value: "medical", label: "Medical (Außergewöhnliche Belastung)" },
  { value: "education", label: "Education / Fortbildung" },
] as const;

export interface UserProfile {
  id: number;
  email: string;
  full_name: string | null;
  telegram_id: number | null;
  tax_profile: TaxProfile;
  annual_gross_income: string | number | null;
  custom_marginal_tax_rate: string | number | null;
  created_at: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: UserProfile;
}

export interface TelegramLinkCodeResponse {
  code: string;
  expires_at: string;
  bot_command: string;
}

export interface VatBreakdownItem {
  rate: string | number;
  net_amount: string | number;
  tax_amount: string | number;
  gross_amount: string | number;
}

export interface LineItem {
  id: number;
  receipt_id: number;
  name: string;
  price: string | number;
  category: string | null;
  subcategory: string | null;
  vat_rate: string | number | null;
  is_tax_deductible: boolean;
  deduction_type: string;
}

export interface Receipt {
  id: number;
  user_id: number | null;
  telegram_id: number | null;
  merchant_name: string | null;
  merchant_address: string | null;
  merchant_vat_id: string | null;
  receipt_number: string | null;
  document_type: string;
  payment_method: string;
  total_amount: string | number;
  total_net: string | number | null;
  total_tax: string | number | null;
  tip_amount: string | number | null;
  vat_breakdown: VatBreakdownItem[];
  currency: string;
  date: string | null;
  status: string;
  notes: string | null;
  has_file_available: boolean;
  needs_beleg_retention_hint: boolean;
  items: LineItem[];
}

export interface PaginatedReceipts {
  items: Receipt[];
  total: number;
  page: number;
  page_size: number;
}

export interface MonthlyTrendPoint {
  month: string;
  label: string;
  total_spent: string | number;
  deductible_spent: string | number;
  non_deductible_spent: string | number;
  vat_paid: string | number;
}

export interface SubcategoryBreakdown {
  subcategory: string;
  total_spent: string | number;
  item_count: number;
}

export interface CategoryBreakdown {
  category: string;
  total_spent: string | number;
  deductible_spent: string | number;
  non_deductible_spent: string | number;
  item_count: number;
  subcategories: SubcategoryBreakdown[];
}

export interface MerchantSummary {
  merchant_name: string;
  total_spent: string | number;
  receipt_count: number;
}

export interface NonEurCurrencySummary {
  currency: string;
  receipt_count: number;
  total_amount: string | number;
}

export interface AnalyticsSummary {
  year: number | null;
  receipt_count: number;
  total_spent: string | number;
  total_vat_paid: string | number;
  deductible_spent: string | number;
  non_deductible_spent: string | number;
  monthly_trend: MonthlyTrendPoint[];
  by_category: CategoryBreakdown[];
  top_merchants: MerchantSummary[];
  non_eur_totals: NonEurCurrencySummary[];
}

export interface VatRateSummary {
  rate: string | number;
  label: string;
  net_amount: string | number;
  tax_amount: string | number;
  gross_amount: string | number;
}

export interface GwgItemHint {
  receipt_id: number;
  item_name: string;
  merchant_name: string | null;
  net_amount: string | number;
  gross_amount: string | number;
  note: string;
}

export interface TaxReport {
  year: number;
  tax_profile: TaxProfile;
  marginal_tax_rate_pct: string | number;
  rate_source: string;
  vat_summary: {
    total_gross: string | number;
    total_net: string | number;
    total_vat_paid: string | number;
    deductible_vat_paid: string | number;
    by_rate: VatRateSummary[];
  };
  werbungskosten_gross_total: string | number;
  betriebsausgaben_net_total: string | number;
  non_deductible_bewirtung_30: string | number;
  pauschbetrag_applied: string | number;
  pauschbetrag_remaining: string | number;
  taxable_income_reduction: string | number;
  income_tax_savings: string | number;
  vorsteuer_recoverable: string | number;
  handwerker_eligible_gross: string | number;
  handwerker_credit: string | number;
  handwerker_cash_disallowed: string | number;
  estimated_total_refund: string | number;
  gwg_items: GwgItemHint[];
  excluded_non_eur: NonEurCurrencySummary[];
  warnings: string[];
}
