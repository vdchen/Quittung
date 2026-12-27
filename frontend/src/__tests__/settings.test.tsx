import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthContext } from "../context/AuthContext";
import SettingsPage from "../pages/SettingsPage";

describe("SettingsPage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("generates a Telegram /link command and displays it", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation((url) => {
      if (String(url).includes("/auth/telegram-link-code")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              code: "ABCD2345",
              expires_at: "2026-12-27T17:00:00Z",
              bot_command: "/link ABCD2345",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.resolve(new Response("{}", { status: 200 }));
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const user = userEvent.setup();
    render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider
          value={{
            user: {
              id: 1,
              email: "anna@example.de",
              full_name: "Anna",
              telegram_id: null,
              tax_profile: "employee",
              annual_gross_income: "60000.00",
              custom_marginal_tax_rate: null,
              created_at: "2026-12-27T10:00:00Z",
            },
            isLoading: false,
            login: vi.fn(),
            register: vi.fn(),
            logout: vi.fn(),
            refreshUser: vi.fn(),
          }}
        >
          <SettingsPage />
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    await user.click(screen.getByRole("button", { name: /generate link code/i }));
    expect(await screen.findByText("/link ABCD2345")).toBeInTheDocument();
  });

  it("saves tax profile changes, copies link command, and unlinks an existing Telegram account", async () => {
    const refreshUser = vi.fn().mockResolvedValue(undefined);
    let patchBody: Record<string, unknown> | null = null;
    let unlinkCalled = false;

    vi.spyOn(globalThis, "fetch").mockImplementation((url, init) => {
      const u = String(url);
      if (init?.method === "PATCH" && u.includes("/auth/me")) {
        patchBody = JSON.parse(String(init.body));
        return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
      }
      if (u.includes("/auth/telegram-link-code")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              code: "COPY9999",
              expires_at: "2026-12-27T17:00:00Z",
              bot_command: "/link COPY9999",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (init?.method === "DELETE" && u.includes("/auth/telegram-link")) {
        unlinkCalled = true;
        return Promise.resolve(new Response(JSON.stringify({}), { status: 200 }));
      }
      return Promise.resolve(new Response("{}", { status: 200 }));
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const user = userEvent.setup();
    const writeText = vi.spyOn(navigator.clipboard, "writeText").mockResolvedValue(undefined);
    render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider
          value={{
            user: {
              id: 1,
              email: "anna@example.de",
              full_name: "Anna",
              telegram_id: 987654,
              tax_profile: "employee",
              annual_gross_income: "60000.00",
              custom_marginal_tax_rate: null,
              created_at: "2026-12-27T10:00:00Z",
            },
            isLoading: false,
            login: vi.fn(),
            register: vi.fn(),
            logout: vi.fn(),
            refreshUser,
          }}
        >
          <SettingsPage />
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    // Save updated profile
    await user.selectOptions(screen.getByLabelText(/tax status/i), "freelancer");
    await user.clear(screen.getByLabelText(/custom marginal rate/i));
    await user.type(screen.getByLabelText(/custom marginal rate/i), "38.5");
    await user.click(screen.getByRole("button", { name: /save settings/i }));

    expect(await screen.findByText(/profile settings saved/i)).toBeInTheDocument();
    expect(patchBody).toMatchObject({
      tax_profile: "freelancer",
      custom_marginal_tax_rate: "38.5",
    });
    expect(refreshUser).toHaveBeenCalled();

    // Generate & copy link command
    await user.click(screen.getByRole("button", { name: /generate link code/i }));
    await screen.findByText("/link COPY9999");
    await user.click(screen.getByRole("button", { name: /copy/i }));
    expect(writeText).toHaveBeenCalledWith("/link COPY9999");
    expect(await screen.findByText(/copied/i)).toBeInTheDocument();

    // Unlink existing Telegram account
    await user.click(screen.getByRole("button", { name: /unlink/i }));
    expect(unlinkCalled).toBe(true);
  });
});
