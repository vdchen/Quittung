import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import DashboardPage from "../pages/DashboardPage";

describe("DashboardPage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders KPIs, Refundable vs Non-Refundable split, and expands Groceries subcategories", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((url) => {
      const u = String(url);
      if (u.includes("/analytics/summary")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              year: 2026,
              receipt_count: 5,
              total_spent: "1450.00",
              total_vat_paid: "210.40",
              deductible_spent: "1190.00",
              non_deductible_spent: "260.00",
              monthly_trend: [
                { month: "2026-03", label: "Mar 2026", total_spent: "260.00", deductible_spent: "0.00", non_deductible_spent: "260.00", vat_paid: "17.01" },
                { month: "2026-04", label: "Apr 2026", total_spent: "1190.00", deductible_spent: "1190.00", non_deductible_spent: "0.00", vat_paid: "190.00" },
              ],
              by_category: [
                {
                  category: "Work Equipment",
                  total_spent: "1190.00",
                  deductible_spent: "1190.00",
                  non_deductible_spent: "0.00",
                  item_count: 1,
                  subcategories: [],
                },
                {
                  category: "Groceries",
                  total_spent: "260.00",
                  deductible_spent: "0.00",
                  non_deductible_spent: "260.00",
                  item_count: 6,
                  subcategories: [
                    { subcategory: "Dairy", total_spent: "110.00", item_count: 3 },
                    { subcategory: "Bakery", total_spent: "150.00", item_count: 3 },
                  ],
                },
              ],
              top_merchants: [{ merchant_name: "Cyberport", total_spent: "1190.00", receipt_count: 1 }],
              non_eur_totals: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({
            year: 2026,
            tax_profile: "employee",
            marginal_tax_rate_pct: "35.00",
            rate_source: "estg_32a_tariff",
            vat_summary: { total_gross: "1450.00", total_net: "1239.60", total_vat_paid: "210.40", deductible_vat_paid: "190.00", by_rate: [] },
            werbungskosten_gross_total: "1190.00",
            betriebsausgaben_net_total: "1000.00",
            non_deductible_bewirtung_30: "0.00",
            pauschbetrag_applied: "1230.00",
            pauschbetrag_remaining: "40.00",
            taxable_income_reduction: "0.00",
            income_tax_savings: "0.00",
            vorsteuer_recoverable: "0.00",
            handwerker_eligible_gross: "0.00",
            handwerker_credit: "0.00",
            handwerker_cash_disallowed: "0.00",
            estimated_total_refund: "185.00",
            gwg_items: [],
            excluded_non_eur: [],
            warnings: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const user = userEvent.setup();
    render(
      <QueryClientProvider client={qc}>
        <DashboardPage />
      </QueryClientProvider>,
    );

    expect(await screen.findByText(/1\.450,00\s*€/)).toBeInTheDocument();
    expect(screen.getByText(/210,40\s*€/)).toBeInTheDocument();
    expect(screen.getByText(/185,00\s*€/)).toBeInTheDocument();

    // Groceries subcategory drill-down expands on click
    const groceriesBtn = screen.getByRole("button", { name: /groceries/i });
    await user.click(groceriesBtn);
    expect(await screen.findByText("Dairy")).toBeInTheDocument();
    expect(screen.getByText("Bakery")).toBeInTheDocument();
  });
});
