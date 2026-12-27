import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import ReceiptsPage from "../pages/ReceiptsPage";

const mockReceipt = {
  id: 10,
  user_id: 1,
  telegram_id: null,
  merchant_name: "EDEKA Center",
  merchant_address: "Berlin",
  merchant_vat_id: "DE123",
  receipt_number: "BON-1",
  document_type: "receipt",
  payment_method: "card",
  total_amount: "310.00",
  total_net: "260.50",
  total_tax: "49.50",
  tip_amount: null,
  vat_breakdown: [],
  currency: "EUR",
  date: "2026-04-12T10:00:00Z",
  status: "completed",
  notes: null,
  has_file_available: false,
  needs_beleg_retention_hint: true,
  items: [
    {
      id: 101,
      receipt_id: 10,
      name: "Druckerpapier A4",
      price: "310.00",
      category: "Groceries",
      subcategory: "Household",
      vat_rate: "19.00",
      is_tax_deductible: true,
      deduction_type: "werbungskosten",
    },
  ],
};

describe("ReceiptsPage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("displays Belegvorhaltepflicht reminder and supports inline item category editing", async () => {
    let patchCalled = false;
    vi.spyOn(globalThis, "fetch").mockImplementation((url, init) => {
      const u = String(url);
      if (init?.method === "PATCH" && u.includes("/items/101")) {
        patchCalled = true;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              ...mockReceipt,
              items: [{ ...mockReceipt.items[0], category: "Office Supplies", subcategory: null }],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({ items: [mockReceipt], total: 1, page: 1, page_size: 20 }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const user = userEvent.setup();
    render(
      <QueryClientProvider client={qc}>
        <ReceiptsPage />
      </QueryClientProvider>,
    );

    expect(await screen.findByText("EDEKA Center")).toBeInTheDocument();
    expect(screen.getByText(/keep original/i)).toBeInTheDocument();

    await user.click(screen.getByText("EDEKA Center"));
    expect(await screen.findByText("Druckerpapier A4")).toBeInTheDocument();
    expect(screen.getByText(/belegvorhaltepflicht/i)).toBeInTheDocument();

    const catSelect = screen.getByLabelText(/^category for druckerpapier a4$/i);
    await user.selectOptions(catSelect, "Office Supplies");

    await waitFor(() => {
      expect(patchCalled).toBe(true);
    });
  });

  it("uploads a receipt, polls until completion, toggles deductibility, and deletes the receipt", async () => {
    let deleteCalled = false;
    let pollCount = 0;
    const itemPatchPayloads: Array<Record<string, unknown>> = [];

    vi.spyOn(globalThis, "fetch").mockImplementation((url, init) => {
      const u = String(url);
      if (u.includes("/receipts/upload/status/task-upload-1")) {
        pollCount += 1;
        return Promise.resolve(
          new Response(
            JSON.stringify({
              task_id: "task-upload-1",
              status: "SUCCESS",
              result: { status: "success", id: 10 },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (u.includes("/receipts/upload") && init?.method === "POST") {
        return Promise.resolve(
          new Response(
            JSON.stringify({ task_id: "task-upload-1", status: "Processing" }),
            { status: 202, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (init?.method === "PATCH" && u.includes("/items/101")) {
        itemPatchPayloads.push(JSON.parse(String(init.body)));
        return Promise.resolve(
          new Response(
            JSON.stringify({
              ...mockReceipt,
              items: [{ ...mockReceipt.items[0], is_tax_deductible: false }],
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (init?.method === "DELETE" && u.includes("/receipts/10")) {
        deleteCalled = true;
        return Promise.resolve(new Response(null, { status: 204 }));
      }
      return Promise.resolve(
        new Response(
          JSON.stringify({ items: [mockReceipt], total: 1, page: 1, page_size: 20 }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const user = userEvent.setup();
    const { container } = render(
      <QueryClientProvider client={qc}>
        <ReceiptsPage />
      </QueryClientProvider>,
    );

    expect(await screen.findByText("EDEKA Center")).toBeInTheDocument();

    // Upload a PDF receipt and wait for polling completion banner
    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    const file = new File(["%PDF-1.4 fake"], "invoice.pdf", { type: "application/pdf" });
    await user.upload(fileInput, file);

    expect(await screen.findByText(/extracted and saved successfully/i, {}, { timeout: 4000 })).toBeInTheDocument();
    expect(pollCount).toBe(1);

    // Dismiss upload banner
    await user.click(screen.getByRole("button", { name: /dismiss upload status/i }));
    expect(screen.queryByText(/extracted and saved successfully/i)).not.toBeInTheDocument();

    // Open drawer, toggle subcategory and deductible checkbox, then delete receipt
    await user.click(screen.getByText("EDEKA Center"));
    const subSelect = await screen.findByLabelText(/subcategory for druckerpapier a4/i);
    await user.selectOptions(subSelect, "Deposit");
    await user.click(screen.getByRole("checkbox", { name: /tax-deductible/i }));

    await waitFor(() => {
      expect(itemPatchPayloads.length).toBeGreaterThanOrEqual(2);
    });

    await user.click(screen.getByRole("button", { name: /delete receipt/i }));
    await waitFor(() => {
      expect(deleteCalled).toBe(true);
    });
  });
});
