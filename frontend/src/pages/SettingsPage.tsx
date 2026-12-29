import { useMutation } from "@tanstack/react-query";
import { Check, Copy, Link2, Unlink } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useAuth } from "../context/AuthContext";
import { authApi } from "../lib/api";
import type { TaxProfile, TelegramLinkCodeResponse } from "../types/api";

export default function SettingsPage() {
  const { user, refreshUser } = useAuth();

  const [fullName, setFullName] = useState(user?.full_name ?? "");
  const [taxProfile, setTaxProfile] = useState<TaxProfile>(user?.tax_profile ?? "employee");
  const [annualIncome, setAnnualIncome] = useState(
    user?.annual_gross_income != null ? String(user.annual_gross_income) : "",
  );
  const [customRate, setCustomRate] = useState(
    user?.custom_marginal_tax_rate != null ? String(user.custom_marginal_tax_rate) : "",
  );
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const [linkCode, setLinkCode] = useState<TelegramLinkCodeResponse | null>(null);
  const [copied, setCopied] = useState(false);

  const saveProfileMutation = useMutation({
    mutationFn: () =>
      authApi.updateProfile({
        full_name: fullName || null,
        tax_profile: taxProfile,
        annual_gross_income: annualIncome.trim() ? annualIncome : null,
        custom_marginal_tax_rate: customRate.trim() ? customRate : null,
      }),
    onSuccess: async () => {
      await refreshUser();
      setSavedMsg("Profile settings saved.");
    },
  });

  const generateCodeMutation = useMutation({
    mutationFn: () => authApi.createTelegramLinkCode(),
    onSuccess: (data) => {
      setLinkCode(data);
      setCopied(false);
    },
  });

  const unlinkMutation = useMutation({
    mutationFn: () => authApi.unlinkTelegram(),
    onSuccess: async () => {
      setLinkCode(null);
      await refreshUser();
    },
  });

  const handleSave = (e: FormEvent) => {
    e.preventDefault();
    setSavedMsg(null);
    saveProfileMutation.mutate();
  };

  const handleCopy = async () => {
    if (!linkCode) return;
    await navigator.clipboard?.writeText(linkCode.bot_command);
    setCopied(true);
  };

  return (
    <div className="space-y-6 max-w-2xl">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
          Settings
        </h1>
        <p className="text-sm text-slate-500 mt-0.5">
          Manage your German tax profile defaults and link your Telegram bot account.
        </p>
      </div>

      {/* Tax Profile Form */}
      <form
        onSubmit={handleSave}
        className="bg-white border border-slate-200 rounded-xl p-6 space-y-4"
      >
        <h2 className="text-sm font-semibold text-slate-900">Tax Profile</h2>

        {savedMsg && (
          <div className="px-3.5 py-2 rounded-lg bg-emerald-50 border border-emerald-200 text-xs text-emerald-800">
            {savedMsg}
          </div>
        )}

        <div>
          <label htmlFor="settings-name" className="block text-xs font-medium text-slate-700 mb-1">
            Full name
          </label>
          <input
            id="settings-name"
            type="text"
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            className="w-full px-3 py-2 text-sm rounded-lg border border-slate-200"
          />
        </div>

        <div>
          <label htmlFor="settings-profile" className="block text-xs font-medium text-slate-700 mb-1">
            Tax status
          </label>
          <select
            id="settings-profile"
            value={taxProfile}
            onChange={(e) => setTaxProfile(e.target.value as TaxProfile)}
            className="w-full px-3 py-2 text-sm rounded-lg border border-slate-200 bg-white"
          >
            <option value="employee">Employee (Arbeitnehmer · €1,230 Pauschbetrag)</option>
            <option value="freelancer">Freelancer (Selbstständig · Vorsteuerabzug)</option>
          </select>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label htmlFor="settings-income" className="block text-xs font-medium text-slate-700 mb-1">
              Annual gross income (EUR)
            </label>
            <input
              id="settings-income"
              type="number"
              min={0}
              step="100"
              value={annualIncome}
              onChange={(e) => setAnnualIncome(e.target.value)}
              placeholder="60000"
              className="w-full px-3 py-2 text-sm rounded-lg border border-slate-200 font-mono-num"
            />
          </div>

          <div>
            <label htmlFor="settings-rate" className="block text-xs font-medium text-slate-700 mb-1">
              Custom marginal rate (%)
            </label>
            <input
              id="settings-rate"
              type="number"
              min={0}
              max={45}
              step="0.5"
              value={customRate}
              onChange={(e) => setCustomRate(e.target.value)}
              placeholder="Optional override"
              className="w-full px-3 py-2 text-sm rounded-lg border border-slate-200 font-mono-num"
            />
          </div>
        </div>

        <button
          type="submit"
          disabled={saveProfileMutation.isPending}
          className="px-4 py-2 rounded-lg bg-slate-900 text-white text-sm font-medium hover:bg-slate-800 cursor-pointer"
        >
          {saveProfileMutation.isPending ? "Saving..." : "Save settings"}
        </button>
      </form>

      {/* Telegram Account Linking */}
      <div className="bg-white border border-slate-200 rounded-xl p-6 space-y-4">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">
              Telegram Account Linking
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Connect your Telegram bot to automatically sync past and future mobile receipts.
            </p>
          </div>
          {user?.telegram_id ? (
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-medium bg-emerald-50 text-emerald-700">
              Linked (#{user.telegram_id})
            </span>
          ) : (
            <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-medium bg-slate-100 text-slate-600">
              Not linked
            </span>
          )}
        </div>

        {linkCode && (
          <div className="p-4 rounded-lg bg-slate-50 border border-slate-200 flex items-center justify-between gap-3">
            <div>
              <div className="text-xs text-slate-500 mb-1">
                Send this command to your Quittung Telegram Bot within 10 minutes:
              </div>
              <code className="text-sm font-semibold font-mono-num text-slate-900">
                {linkCode.bot_command}
              </code>
            </div>
            <button
              type="button"
              onClick={() => void handleCopy()}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 bg-white text-xs font-medium hover:bg-slate-100 cursor-pointer"
            >
              {copied ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
              <span>{copied ? "Copied" : "Copy"}</span>
            </button>
          </div>
        )}

        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => generateCodeMutation.mutate()}
            disabled={generateCodeMutation.isPending}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-slate-900 text-white text-sm font-medium hover:bg-slate-800 cursor-pointer"
          >
            <Link2 className="h-4 w-4" />
            <span>Generate link code</span>
          </button>

          {user?.telegram_id && (
            <button
              type="button"
              onClick={() => unlinkMutation.mutate()}
              disabled={unlinkMutation.isPending}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg border border-rose-200 text-rose-700 text-sm font-medium hover:bg-rose-50 cursor-pointer"
            >
              <Unlink className="h-4 w-4" />
              <span>Unlink</span>
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
