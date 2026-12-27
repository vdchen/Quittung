import type {
  AnalyticsSummary,
  AuthResponse,
  PaginatedReceipts,
  Receipt,
  TaxProfile,
  TaxReport,
  TelegramLinkCodeResponse,
  UserProfile,
} from "../types/api";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

let accessToken: string | null = null;
let refreshPromise: Promise<string | null> | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function getAccessToken(): string | null {
  return accessToken;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function tryRefreshToken(): Promise<string | null> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      try {
        const res = await fetch(`${API_BASE}/auth/refresh`, {
          method: "POST",
          credentials: "include",
        });
        if (!res.ok) {
          accessToken = null;
          return null;
        }
        const data = (await res.json()) as AuthResponse;
        accessToken = data.access_token;
        return data.access_token;
      } catch {
        accessToken = null;
        return null;
      } finally {
        refreshPromise = null;
      }
    })();
  }
  return refreshPromise;
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
  retryOn401 = true,
): Promise<T> {
  const headers = new Headers(options.headers);
  if (accessToken && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
    credentials: "include",
  });

  if (res.status === 401 && retryOn401 && !path.startsWith("/auth/login") && !path.startsWith("/auth/register") && !path.startsWith("/auth/refresh")) {
    const newToken = await tryRefreshToken();
    if (newToken) {
      return apiFetch<T>(path, options, false);
    }
  }

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") {
        detail = body.detail;
      }
    } catch {
      // Ignore non-JSON error body
    }
    throw new ApiError(res.status, detail);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export const authApi = {
  register: (payload: { email: string; password: string; full_name?: string }) =>
    apiFetch<AuthResponse>("/auth/register", { method: "POST", body: JSON.stringify(payload) }),
  login: (payload: { email: string; password: string }) =>
    apiFetch<AuthResponse>("/auth/login", { method: "POST", body: JSON.stringify(payload) }),
  refresh: () =>
    apiFetch<AuthResponse>("/auth/refresh", { method: "POST" }, false),
  logout: () =>
    apiFetch<{ status: string }>("/auth/logout", { method: "POST" }, false),
  me: () => apiFetch<UserProfile>("/auth/me"),
  updateProfile: (payload: {
    full_name?: string | null;
    tax_profile?: TaxProfile;
    annual_gross_income?: string | number | null;
    custom_marginal_tax_rate?: string | number | null;
  }) => apiFetch<UserProfile>("/auth/me", { method: "PATCH", body: JSON.stringify(payload) }),
  createTelegramLinkCode: () =>
    apiFetch<TelegramLinkCodeResponse>("/auth/telegram-link-code", { method: "POST" }),
  unlinkTelegram: () =>
    apiFetch<UserProfile>("/auth/telegram-link", { method: "DELETE" }),
};

export interface ReceiptQueryParams {
  page?: number;
  page_size?: number;
  search?: string;
  category?: string;
  deductible_only?: boolean;
  year?: number;
  month?: number;
}

export const receiptsApi = {
  list: (params: ReceiptQueryParams = {}) => {
    const qs = new URLSearchParams();
    if (params.page) qs.set("page", String(params.page));
    if (params.page_size) qs.set("page_size", String(params.page_size));
    if (params.search?.trim()) qs.set("search", params.search.trim());
    if (params.category) qs.set("category", params.category);
    if (typeof params.deductible_only === "boolean") {
      qs.set("deductible_only", String(params.deductible_only));
    }
    if (params.year) qs.set("year", String(params.year));
    if (params.month) qs.set("month", String(params.month));
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return apiFetch<PaginatedReceipts>(`/receipts${suffix}`);
  },
  get: (id: number) => apiFetch<Receipt>(`/receipts/${id}`),
  update: (id: number, payload: Partial<Pick<Receipt, "merchant_name" | "payment_method" | "document_type" | "notes">>) =>
    apiFetch<Receipt>(`/receipts/${id}`, { method: "PATCH", body: JSON.stringify(payload) }),
  updateItem: (
    receiptId: number,
    itemId: number,
    payload: {
      name?: string;
      price?: string | number;
      category?: string;
      subcategory?: string | null;
      vat_rate?: string | number | null;
      is_tax_deductible?: boolean;
      deduction_type?: string;
    },
  ) =>
    apiFetch<Receipt>(`/receipts/${receiptId}/items/${itemId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  delete: (id: number) => apiFetch<void>(`/receipts/${id}`, { method: "DELETE" }),
  upload: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return apiFetch<{ task_id: string; status: string }>("/receipts/upload", {
      method: "POST",
      body: form,
    });
  },
  uploadStatus: (taskId: string) =>
    apiFetch<{ task_id: string; status: string; result?: { status: string; id?: number; message?: string }; error?: string }>(
      `/receipts/upload/status/${taskId}`,
    ),
};

export const analyticsApi = {
  summary: (year?: number) => {
    const suffix = year ? `?year=${year}` : "";
    return apiFetch<AnalyticsSummary>(`/analytics/summary${suffix}`);
  },
};

export const taxApi = {
  summary: (year: number) => apiFetch<TaxReport>(`/tax/summary?year=${year}`),
  simulate: (payload: {
    year: number;
    tax_profile: TaxProfile;
    annual_gross_income?: string | number | null;
    custom_marginal_tax_rate?: string | number | null;
  }) => apiFetch<TaxReport>("/tax/simulate", { method: "POST", body: JSON.stringify(payload) }),
};

export const exportsApi = {
  trigger: () => apiFetch<{ task_id: string; message: string; poll_url: string }>("/exports/", { method: "POST" }),
  downloadOrStatus: async (taskId: string): Promise<{ ready: boolean; blob?: Blob; status?: string }> => {
    const headers = new Headers();
    if (accessToken) {
      headers.set("Authorization", `Bearer ${accessToken}`);
    }
    const res = await fetch(`${API_BASE}/exports/status/${taskId}`, {
      headers,
      credentials: "include",
    });
    const contentType = res.headers.get("content-type") ?? "";
    if (res.ok && contentType.includes("spreadsheetml")) {
      return { ready: true, blob: await res.blob() };
    }
    if (!res.ok) {
      throw new ApiError(res.status, "Failed to check export status");
    }
    const body = await res.json();
    return { ready: false, status: body.status };
  },
};
