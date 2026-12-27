import { afterEach, describe, expect, it, vi } from "vitest";
import {
  ApiError,
  apiFetch,
  exportsApi,
  getAccessToken,
  receiptsApi,
  setAccessToken,
} from "../lib/api";
import { formatCurrency, formatDate } from "../lib/format";

describe("apiFetch & API helpers", () => {
  afterEach(() => {
    setAccessToken(null);
    vi.restoreAllMocks();
  });

  it("retries once on 401 after refreshing the access token", async () => {
    setAccessToken("expired-token");
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "Token expired" }), {
          status: 401,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ access_token: "fresh-token", token_type: "bearer", user: { id: 1 } }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );

    const data = await apiFetch<{ ok: boolean }>("/auth/me");
    expect(data).toEqual({ ok: true });
    expect(getAccessToken()).toBe("fresh-token");
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("clears token and throws ApiError when 401 refresh fails", async () => {
    setAccessToken("expired-token");
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "Unauthorized" }), {
          status: 401,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "Revoked" }), { status: 401 }),
      );

    await expect(apiFetch("/receipts")).rejects.toThrow(ApiError);
    expect(getAccessToken()).toBeNull();
  });

  it("builds receipt filter query params and handles 204 delete response", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ items: [], total: 0, page: 2, page_size: 10 }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      )
      .mockResolvedValueOnce(new Response(null, { status: 204 }));

    await receiptsApi.list({
      page: 2,
      page_size: 10,
      search: "REWE",
      category: "Groceries",
      deductible_only: true,
      year: 2026,
      month: 4,
    });
    const calledUrl = String(fetchMock.mock.calls[0][0]);
    expect(calledUrl).toContain("page=2");
    expect(calledUrl).toContain("page_size=10");
    expect(calledUrl).toContain("search=REWE");
    expect(calledUrl).toContain("category=Groceries");
    expect(calledUrl).toContain("deductible_only=true");
    expect(calledUrl).toContain("year=2026");
    expect(calledUrl).toContain("month=4");

    await expect(receiptsApi.delete(99)).resolves.toBeUndefined();
  });

  it("handles exportsApi.downloadOrStatus for blob ready, pending JSON, and error", async () => {
    setAccessToken("jwt-123");
    vi.spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(new Blob(["xlsx-data"]), {
          status: 200,
          headers: {
            "Content-Type":
              "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
          },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ status: "PENDING" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "Not found" }), { status: 404 }),
      );

    const ready = await exportsApi.downloadOrStatus("t1");
    expect(ready.ready).toBe(true);
    expect(ready.blob?.size).toBeGreaterThan(0);
    expect(ready.blob?.type).toContain("spreadsheetml");

    const pending = await exportsApi.downloadOrStatus("t2");
    expect(pending).toEqual({ ready: false, status: "PENDING" });

    await expect(exportsApi.downloadOrStatus("t3")).rejects.toThrow(ApiError);
  });

  it("handles invalid currency codes and missing dates cleanly in format helpers", () => {
    expect(formatCurrency("12.50", "INVALID")).toBe("12.50 INVALID");
    expect(formatCurrency(null)).toMatch(/0,00\s*€/);
    expect(formatDate(null)).toBe("—");
    expect(formatDate("not-a-date")).toBe("not-a-date");
  });
});
