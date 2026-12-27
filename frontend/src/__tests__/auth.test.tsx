import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { setAccessToken } from "../lib/api";

function renderApp(initialEntries = ["/"]) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={initialEntries}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Auth & Protected Routes", () => {
  afterEach(() => {
    setAccessToken(null);
    vi.restoreAllMocks();
  });

  it("redirects unauthenticated users to login and lets them register", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation((url) => {
      const u = String(url);
      if (u.includes("/auth/refresh")) {
        return Promise.resolve(new Response(JSON.stringify({ detail: "Missing cookie" }), { status: 401 }));
      }
      if (u.includes("/auth/register")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              access_token: "test-jwt",
              token_type: "bearer",
              user: {
                id: 1,
                email: "max@example.de",
                full_name: "Max Mustermann",
                telegram_id: null,
                tax_profile: "employee",
                annual_gross_income: null,
                custom_marginal_tax_rate: null,
                created_at: "2026-12-27T10:00:00Z",
              },
            }),
            { status: 201, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (u.includes("/analytics/summary")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              year: 2026,
              receipt_count: 0,
              total_spent: "0.00",
              total_vat_paid: "0.00",
              deductible_spent: "0.00",
              non_deductible_spent: "0.00",
              monthly_trend: [],
              by_category: [],
              top_merchants: [],
              non_eur_totals: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (u.includes("/tax/summary")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              year: 2026,
              tax_profile: "employee",
              marginal_tax_rate_pct: "30.00",
              rate_source: "default_30pct",
              vat_summary: { total_gross: "0.00", total_net: "0.00", total_vat_paid: "0.00", deductible_vat_paid: "0.00", by_rate: [] },
              werbungskosten_gross_total: "0.00",
              betriebsausgaben_net_total: "0.00",
              non_deductible_bewirtung_30: "0.00",
              pauschbetrag_applied: "1230.00",
              pauschbetrag_remaining: "1230.00",
              taxable_income_reduction: "0.00",
              income_tax_savings: "0.00",
              vorsteuer_recoverable: "0.00",
              handwerker_eligible_gross: "0.00",
              handwerker_credit: "0.00",
              handwerker_cash_disallowed: "0.00",
              estimated_total_refund: "0.00",
              gwg_items: [],
              excluded_non_eur: [],
              warnings: [],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.resolve(new Response("{}", { status: 404 }));
    });

    const user = userEvent.setup();
    renderApp(["/"]);

    expect(await screen.findByRole("heading", { name: /sign in/i })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /create account/i }));
    await user.type(screen.getByLabelText(/full name/i), "Max Mustermann");
    await user.type(screen.getByLabelText(/email/i), "max@example.de");
    await user.type(screen.getByLabelText(/password/i), "StrongPassword2026!");
    await user.click(screen.getByRole("button", { name: /register/i }));

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /dashboard/i })).toBeInTheDocument();
    });
    expect(fetchMock).toHaveBeenCalled();
  });

  it("shows error alert on bad login, signs in with valid credentials, and signs out cleanly", async () => {
    let loginAttempt = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation((url) => {
      const u = String(url);
      if (u.includes("/auth/refresh")) {
        return Promise.resolve(new Response("{}", { status: 401 }));
      }
      if (u.includes("/auth/login")) {
        loginAttempt += 1;
        if (loginAttempt === 1) {
          return Promise.resolve(
            new Response(JSON.stringify({ detail: "Invalid email or password" }), {
              status: 401,
              headers: { "Content-Type": "application/json" },
            }),
          );
        }
        return Promise.resolve(
          new Response(
            JSON.stringify({
              access_token: "login-jwt",
              token_type: "bearer",
              user: {
                id: 2,
                email: "lisa@example.de",
                full_name: "Lisa",
                telegram_id: null,
                tax_profile: "freelancer",
                annual_gross_income: "80000.00",
                custom_marginal_tax_rate: null,
                created_at: "2026-12-27T10:00:00Z",
              },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (u.includes("/auth/logout")) {
        return Promise.resolve(new Response(JSON.stringify({ status: "logged_out" }), { status: 200 }));
      }
      if (u.includes("/analytics/summary")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              year: 2026,
              receipt_count: 0,
              total_spent: "0.00",
              total_vat_paid: "0.00",
              deductible_spent: "0.00",
              non_deductible_spent: "0.00",
              monthly_trend: [],
              by_category: [],
              top_merchants: [],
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
            tax_profile: "freelancer",
            marginal_tax_rate_pct: "40.00",
            rate_source: "estg_32a_tariff",
            vat_summary: { total_gross: "0.00", total_net: "0.00", total_vat_paid: "0.00", deductible_vat_paid: "0.00", by_rate: [] },
            werbungskosten_gross_total: "0.00",
            betriebsausgaben_net_total: "0.00",
            non_deductible_bewirtung_30: "0.00",
            pauschbetrag_applied: "0.00",
            pauschbetrag_remaining: "0.00",
            taxable_income_reduction: "0.00",
            income_tax_savings: "0.00",
            vorsteuer_recoverable: "0.00",
            handwerker_eligible_gross: "0.00",
            handwerker_credit: "0.00",
            handwerker_cash_disallowed: "0.00",
            estimated_total_refund: "0.00",
            gwg_items: [],
            excluded_non_eur: [],
            warnings: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );
    });

    const user = userEvent.setup();
    renderApp(["/login"]);

    await user.type(screen.getByLabelText(/email/i), "lisa@example.de");
    await user.type(screen.getByLabelText(/password/i), "wrong");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/invalid email or password/i);

    await user.clear(screen.getByLabelText(/password/i));
    await user.type(screen.getByLabelText(/password/i), "CorrectPassword2026!");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));

    expect(await screen.findByRole("heading", { name: /dashboard/i })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /sign out/i }));
    expect(await screen.findByRole("heading", { name: /sign in/i })).toBeInTheDocument();
  });
});
