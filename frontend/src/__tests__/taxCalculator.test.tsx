import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import TaxCalculatorPage from "../pages/TaxCalculatorPage";

describe("TaxCalculatorPage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("switches between Employee and Freelancer mode and renders MwSt, GWG hint, and cash Handwerker warning", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((url) => {
      const u = String(url);
      if (u.includes("/tax/simulate")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              year: 2026,
              tax_profile: "freelancer",
              marginal_tax_rate_pct: "38.00",
              rate_source: "custom_rate",
              vat_summary: {
                total_gross: "1690.00",
                total_net: "1420.17",
                total_vat_paid: "269.83",
                deductible_vat_paid: "269.83",
                by_rate: [{ rate: "19.00", label: "19% MwSt", net_amount: "1420.17", tax_amount: "269.83", gross_amount: "1690.00" }],
              },
              werbungskosten_gross_total: "1690.00",
              betriebsausgaben_net_total: "1420.17",
              non_deductible_bewirtung_30: "30.00",
              pauschbetrag_applied: "0.00",
              pauschbetrag_remaining: "0.00",
              taxable_income_reduction: "1420.17",
              income_tax_savings: "539.66",
              vorsteuer_recoverable: "269.83",
              handwerker_eligible_gross: "200.00",
              handwerker_credit: "40.00",
              handwerker_cash_disallowed: "150.00",
              estimated_total_refund: "849.49",
              gwg_items: [
                {
                  receipt_id: 2,
                  item_name: "ThinkPad X1",
                  merchant_name: "Cyberport",
                  net_amount: "1000.00",
                  gross_amount: "1190.00",
                  note: "Net price exceeds €800 GWG threshold",
                },
              ],
              excluded_non_eur: [],
              warnings: ["€150.00 in Handwerker expenses was paid in cash and is ineligible for § 35a EStG."],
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
            vat_summary: {
              total_gross: "1690.00",
              total_net: "1420.17",
              total_vat_paid: "269.83",
              deductible_vat_paid: "269.83",
              by_rate: [{ rate: "19.00", label: "19% MwSt", net_amount: "1420.17", tax_amount: "269.83", gross_amount: "1690.00" }],
            },
            werbungskosten_gross_total: "1690.00",
            betriebsausgaben_net_total: "1420.17",
            non_deductible_bewirtung_30: "30.00",
            pauschbetrag_applied: "1230.00",
            pauschbetrag_remaining: "0.00",
            taxable_income_reduction: "460.00",
            income_tax_savings: "161.00",
            vorsteuer_recoverable: "0.00",
            handwerker_eligible_gross: "200.00",
            handwerker_credit: "40.00",
            handwerker_cash_disallowed: "150.00",
            estimated_total_refund: "201.00",
            gwg_items: [
              {
                receipt_id: 2,
                item_name: "ThinkPad X1",
                merchant_name: "Cyberport",
                net_amount: "1000.00",
                gross_amount: "1190.00",
                note: "Net price exceeds €800 GWG threshold",
              },
            ],
            excluded_non_eur: [],
            warnings: ["€150.00 in Handwerker expenses was paid in cash and is ineligible for § 35a EStG."],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const user = userEvent.setup();
    render(
      <QueryClientProvider client={qc}>
        <TaxCalculatorPage />
      </QueryClientProvider>,
    );

    expect(await screen.findByText(/201,00\s*€/)).toBeInTheDocument();
    expect(screen.getByText(/19% MwSt/)).toBeInTheDocument();
    expect(screen.getByText(/ThinkPad X1/)).toBeInTheDocument();
    expect(screen.getByText(/paid in cash/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /freelancer/i }));
    expect(await screen.findByText(/849,49\s*€/)).toBeInTheDocument();
    expect(screen.getByText(/Vorsteuer Recovery/i)).toBeInTheDocument();
  });
});
