import { useMutation, useQuery } from "@tanstack/react-query";
import { AlertTriangle, Download, Info } from "lucide-react";
import { useState } from "react";
import { exportsApi, taxApi } from "../lib/api";
import { formatCurrency, toNum } from "../lib/format";
import type { TaxProfile, TaxReport } from "../types/api";

const YEARS = [2024, 2025, 2026];

export default function TaxCalculatorPage() {
  const [year, setYear] = useState<number>(2026);
  const [simProfile, setSimProfile] = useState<TaxProfile | null>(null);
  const [customRate, setCustomRate] = useState<string>("");
  const [exportMsg, setExportMsg] = useState<string | null>(null);

  const savedQuery = useQuery({
    queryKey: ["tax-summary", year],
    queryFn: () => taxApi.summary(year),
  });

  const simMutation = useMutation({
    mutationFn: (payload: {
      year: number;
      tax_profile: TaxProfile;
      custom_marginal_tax_rate?: string | null;
    }) => taxApi.simulate(payload),
  });

  const report: TaxReport | undefined = simMutation.data ?? savedQuery.data;
  const activeProfile: TaxProfile = simProfile ?? report?.tax_profile ?? "employee";

  const triggerSim = (nextProfile: TaxProfile, nextRate: string) => {
    setSimProfile(nextProfile);
    setCustomRate(nextRate);
    simMutation.mutate({
      year,
      tax_profile: nextProfile,
      custom_marginal_tax_rate: nextRate.trim() ? nextRate : null,
    });
  };

  const handleExportExcel = async () => {
    setExportMsg("Generating Tax Summary Excel report...");
    try {
      const { task_id } = await exportsApi.trigger();
      for (let i = 0; i < 20; i++) {
        await new Promise((r) => setTimeout(r, 1200));
        const res = await exportsApi.downloadOrStatus(task_id);
        if (res.ready && res.blob) {
          const url = URL.createObjectURL(res.blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = `quittung_tax_${year}.xlsx`;
          a.click();
          URL.revokeObjectURL(url);
          setExportMsg("Report downloaded.");
          return;
        }
      }
      setExportMsg("Export is still running — please retry in a moment.");
    } catch (err) {
      setExportMsg(err instanceof Error ? err.message : "Export failed");
    }
  };

  const pauschProgress = Math.min(
    100,
    (toNum(report?.werbungskosten_gross_total) / 1230) * 100,
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            Tax Calculator
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            German MwSt (7% / 19%) tracker &amp; § 32a EStG refund estimator.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <select
            value={year}
            onChange={(e) => {
              setYear(Number(e.target.value));
              simMutation.reset();
            }}
            className="px-3 py-2 rounded-lg border border-slate-200 bg-white text-sm font-medium"
          >
            {YEARS.map((y) => (
              <option key={y} value={y}>
                {y}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => void handleExportExcel()}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-slate-900 text-white text-sm font-medium hover:bg-slate-800 cursor-pointer"
          >
            <Download className="h-4 w-4" />
            <span>Export .xlsx</span>
          </button>
        </div>
      </div>

      {exportMsg && (
        <div className="px-4 py-2.5 rounded-lg bg-slate-100 border border-slate-200 text-xs text-slate-700">
          {exportMsg}
        </div>
      )}

      {/* Simulator Controls */}
      <div className="bg-white border border-slate-200 rounded-xl p-5 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => triggerSim("employee", customRate)}
            className={`px-4 py-2 rounded-lg text-sm font-medium border transition-colors cursor-pointer ${
              activeProfile === "employee"
                ? "bg-slate-900 text-white border-slate-900"
                : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
            }`}
          >
            Employee
          </button>
          <button
            type="button"
            onClick={() => triggerSim("freelancer", customRate)}
            className={`px-4 py-2 rounded-lg text-sm font-medium border transition-colors cursor-pointer ${
              activeProfile === "freelancer"
                ? "bg-slate-900 text-white border-slate-900"
                : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
            }`}
          >
            Freelancer
          </button>
        </div>

        <label className="flex items-center gap-2.5 text-sm text-slate-700">
          <span>Custom marginal rate %</span>
          <input
            type="number"
            min={0}
            max={45}
            step={0.5}
            value={customRate}
            onChange={(e) => triggerSim(activeProfile, e.target.value)}
            placeholder={report ? String(report.marginal_tax_rate_pct) : "30"}
            className="w-24 px-3 py-1.5 rounded-lg border border-slate-200 text-sm font-mono-num"
          />
        </label>
      </div>

      {/* Refund Summary KPIs */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white border border-slate-200 rounded-xl p-5">
          <div className="text-xs font-medium text-slate-500 uppercase tracking-wide">
            Estimated Total Refund
          </div>
          <div className="mt-2 text-2xl font-semibold text-emerald-700 font-mono-num">
            {report ? formatCurrency(report.estimated_total_refund) : "—"}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            At {report?.marginal_tax_rate_pct ?? "—"}% marginal rate
          </div>
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-5">
          <div className="text-xs font-medium text-slate-500 uppercase tracking-wide">
            Income Tax Savings
          </div>
          <div className="mt-2 text-2xl font-semibold text-slate-900 font-mono-num">
            {report ? formatCurrency(report.income_tax_savings) : "—"}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            Taxable reduction: {formatCurrency(report?.taxable_income_reduction)}
          </div>
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-5">
          <div className="text-xs font-medium text-slate-500 uppercase tracking-wide">
            Vorsteuer Recovery
          </div>
          <div className="mt-2 text-2xl font-semibold text-slate-900 font-mono-num">
            {report ? formatCurrency(report.vorsteuer_recoverable) : "—"}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {activeProfile === "freelancer"
              ? "Deductible VAT recoverable"
              : "Freelancer mode only"}
          </div>
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-5">
          <div className="text-xs font-medium text-slate-500 uppercase tracking-wide">
            Handwerker 20% Credit
          </div>
          <div className="mt-2 text-2xl font-semibold text-slate-900 font-mono-num">
            {report ? formatCurrency(report.handwerker_credit) : "—"}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            Eligible: {formatCurrency(report?.handwerker_eligible_gross)}
          </div>
        </div>
      </div>

      {/* Employee €1,230 Pauschbetrag Threshold */}
      {activeProfile === "employee" && report && (
        <div className="bg-white border border-slate-200 rounded-xl p-5">
          <div className="flex items-center justify-between mb-2">
            <span className="text-sm font-semibold text-slate-900">
              Werbungskosten-Pauschbetrag (€1,230.00 threshold)
            </span>
            <span className="text-xs font-mono-num text-slate-600">
              {formatCurrency(report.werbungskosten_gross_total)} / 1.230,00 €
            </span>
          </div>
          <div className="w-full h-2.5 bg-slate-100 rounded-full overflow-hidden">
            <div
              className="h-full bg-emerald-600 rounded-full transition-all"
              style={{ width: `${pauschProgress}%` }}
            />
          </div>
          <p className="text-xs text-slate-500 mt-2">
            {toNum(report.pauschbetrag_remaining) > 0
              ? `${formatCurrency(report.pauschbetrag_remaining)} more in deductible work expenses needed to exceed the standard employee lump sum.`
              : "Threshold exceeded — every additional euro of work expenses directly lowers taxable income."}
          </p>
        </div>
      )}

      {/* Warnings (Cash Handwerker, Non-EUR excluded) */}
      {(report?.warnings ?? []).map((w) => (
        <div
          key={w}
          className="px-4 py-3 rounded-xl bg-amber-50 border border-amber-200 text-sm text-amber-900 flex items-start gap-2.5"
        >
          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-amber-700" />
          <span>{w}</span>
        </div>
      ))}

      {/* Paid VAT (MwSt) Breakdown */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-100">
          <h2 className="text-sm font-semibold text-slate-900">
            Paid VAT (MwSt) Breakdown
          </h2>
        </div>
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 text-xs font-medium text-slate-500 uppercase">
            <tr>
              <th className="px-5 py-2.5">Rate</th>
              <th className="px-5 py-2.5 text-right">Net</th>
              <th className="px-5 py-2.5 text-right">VAT Paid</th>
              <th className="px-5 py-2.5 text-right">Gross</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {(report?.vat_summary.by_rate ?? []).length === 0 ? (
              <tr>
                <td colSpan={4} className="px-5 py-6 text-center text-slate-400">
                  No VAT data recorded for {year}.
                </td>
              </tr>
            ) : (
              report!.vat_summary.by_rate.map((row) => (
                <tr key={row.label}>
                  <td className="px-5 py-3 font-medium text-slate-900">{row.label}</td>
                  <td className="px-5 py-3 text-right font-mono-num text-slate-600">
                    {formatCurrency(row.net_amount)}
                  </td>
                  <td className="px-5 py-3 text-right font-mono-num font-semibold text-slate-900">
                    {formatCurrency(row.tax_amount)}
                  </td>
                  <td className="px-5 py-3 text-right font-mono-num text-slate-600">
                    {formatCurrency(row.gross_amount)}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {/* GWG > €800 net Hints */}
      {(report?.gwg_items ?? []).length > 0 && (
        <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-3">
          <h2 className="text-sm font-semibold text-slate-900">
            GWG / Depreciation Hints (&gt; €800 net)
          </h2>
          {report!.gwg_items.map((item) => (
            <div key={`${item.receipt_id}-${item.item_name}`} className="text-xs text-slate-600 border-l-2 border-slate-300 pl-3">
              <div className="font-semibold text-slate-900">
                {item.item_name} — {formatCurrency(item.net_amount)} net
              </div>
              <div className="mt-0.5">{item.note}</div>
            </div>
          ))}
        </div>
      )}

      {/* Non-binding Disclaimer */}
      <div className="flex items-start gap-2 text-xs text-slate-500">
        <Info className="h-4 w-4 shrink-0 mt-0.5" />
        <span>
          Estimates are based on the German § 32a EStG statutory tariff for informational
          planning only and do not constitute binding tax advice (Steuerberatung).
        </span>
      </div>
    </div>
  );
}
