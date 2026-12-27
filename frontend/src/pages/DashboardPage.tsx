import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight } from "lucide-react";
import { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { analyticsApi, taxApi } from "../lib/api";
import { formatCurrency, toNum } from "../lib/format";

const YEARS = [2024, 2025, 2026];

export default function DashboardPage() {
  const [year, setYear] = useState<number>(2026);
  const [expandedCat, setExpandedCat] = useState<string | null>(null);

  const { data: analytics, isLoading } = useQuery({
    queryKey: ["analytics", year],
    queryFn: () => analyticsApi.summary(year),
  });

  const { data: tax } = useQuery({
    queryKey: ["tax-summary", year],
    queryFn: () => taxApi.summary(year),
  });

  const deductibleVal = toNum(analytics?.deductible_spent);
  const nonDeductibleVal = toNum(analytics?.non_deductible_spent);
  const splitData = [
    { name: "Refundable (Deductible)", value: deductibleVal, color: "#059669" },
    { name: "Non-Refundable (Personal)", value: nonDeductibleVal, color: "#64748b" },
  ].filter((d) => d.value > 0);

  const trendData = (analytics?.monthly_trend ?? []).map((m) => ({
    label: m.label,
    deductible: toNum(m.deductible_spent),
    personal: toNum(m.non_deductible_spent),
  }));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            Dashboard
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            Overview of spending, paid MwSt, and refundable tax deductions.
          </p>
        </div>

        <label className="flex items-center gap-2 text-sm text-slate-600">
          <span>Tax year</span>
          <select
            value={year}
            onChange={(e) => setYear(Number(e.target.value))}
            className="px-3 py-1.5 rounded-lg border border-slate-200 bg-white text-slate-900 text-sm font-medium focus:outline-none focus:ring-2 focus:ring-slate-900/15"
          >
            {YEARS.map((y) => (
              <option key={y} value={y}>
                {y}
              </option>
            ))}
          </select>
        </label>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white border border-slate-200 rounded-xl p-5">
          <div className="text-xs font-medium text-slate-500 uppercase tracking-wide">
            Total Spent (EUR)
          </div>
          <div className="mt-2 text-2xl font-semibold text-slate-900 font-mono-num">
            {isLoading ? "—" : formatCurrency(analytics?.total_spent)}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {analytics?.receipt_count ?? 0} receipts in {year}
          </div>
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-5">
          <div className="text-xs font-medium text-slate-500 uppercase tracking-wide">
            Paid VAT (MwSt)
          </div>
          <div className="mt-2 text-2xl font-semibold text-slate-900 font-mono-num">
            {isLoading ? "—" : formatCurrency(analytics?.total_vat_paid)}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            Combined 7% &amp; 19% VAT
          </div>
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-5">
          <div className="text-xs font-medium text-slate-500 uppercase tracking-wide">
            Deductible Expenses
          </div>
          <div className="mt-2 text-2xl font-semibold text-emerald-700 font-mono-num">
            {isLoading ? "—" : formatCurrency(analytics?.deductible_spent)}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            Personal: {formatCurrency(analytics?.non_deductible_spent)}
          </div>
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-5">
          <div className="text-xs font-medium text-slate-500 uppercase tracking-wide">
            Est. Tax Refund
          </div>
          <div className="mt-2 text-2xl font-semibold text-emerald-700 font-mono-num">
            {tax ? formatCurrency(tax.estimated_total_refund) : "—"}
          </div>
          <div className="mt-1 text-xs text-slate-500 capitalize">
            {tax?.tax_profile ?? "employee"} estimate
          </div>
        </div>
      </div>

      {/* Charts Row */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <div className="lg:col-span-2 bg-white border border-slate-200 rounded-xl p-5">
          <h2 className="text-sm font-semibold text-slate-900 mb-4">
            Monthly Spending Trend
          </h2>
          {trendData.length === 0 ? (
            <div className="h-60 flex items-center justify-center text-sm text-slate-400">
              No EUR receipts recorded for {year} yet.
            </div>
          ) : (
            <div className="h-60 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={trendData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" vertical={false} />
                  <XAxis dataKey="label" tick={{ fontSize: 12, fill: "#64748b" }} axisLine={false} tickLine={false} />
                  <YAxis tick={{ fontSize: 12, fill: "#64748b" }} axisLine={false} tickLine={false} />
                  <Tooltip formatter={(val: number) => formatCurrency(val)} />
                  <Bar dataKey="personal" name="Personal" stackId="a" fill="#94a3b8" radius={[0, 0, 0, 0]} />
                  <Bar dataKey="deductible" name="Tax-Deductible" stackId="a" fill="#059669" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-5 flex flex-col">
          <h2 className="text-sm font-semibold text-slate-900 mb-4">
            Refundable vs. Personal
          </h2>
          {splitData.length === 0 ? (
            <div className="flex-1 flex items-center justify-center text-sm text-slate-400">
              Upload a receipt to see breakdown.
            </div>
          ) : (
            <>
              <div className="h-44 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie
                      data={splitData}
                      dataKey="value"
                      nameKey="name"
                      innerRadius={48}
                      outerRadius={72}
                      paddingAngle={2}
                    >
                      {splitData.map((entry) => (
                        <Cell key={entry.name} fill={entry.color} />
                      ))}
                    </Pie>
                    <Tooltip formatter={(val: number) => formatCurrency(val)} />
                  </PieChart>
                </ResponsiveContainer>
              </div>
              <div className="mt-3 space-y-2 text-xs">
                {splitData.map((entry) => (
                  <div key={entry.name} className="flex items-center justify-between">
                    <span className="flex items-center gap-2 text-slate-600">
                      <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: entry.color }} />
                      {entry.name}
                    </span>
                    <span className="font-mono-num font-medium text-slate-900">
                      {formatCurrency(entry.value)}
                    </span>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      </div>

      {/* Category Breakdown with 2-level Groceries Drill-Down */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-100">
          <h2 className="text-sm font-semibold text-slate-900">
            Categories &amp; Subcategories
          </h2>
          <p className="text-xs text-slate-500 mt-0.5">
            Click categories with subcategories (such as Groceries) to inspect the breakdown.
          </p>
        </div>

        {(analytics?.by_category ?? []).length === 0 ? (
          <div className="px-5 py-10 text-center text-sm text-slate-400">
            No categorized items yet.
          </div>
        ) : (
          <div className="divide-y divide-slate-100">
            {analytics!.by_category.map((cat) => {
              const hasSubs = cat.subcategories.length > 0;
              const isOpen = expandedCat === cat.category;
              return (
                <div key={cat.category}>
                  <button
                    type="button"
                    onClick={() => hasSubs && setExpandedCat(isOpen ? null : cat.category)}
                    className={`w-full px-5 py-3.5 flex items-center justify-between text-left ${
                      hasSubs ? "hover:bg-slate-50 cursor-pointer" : "cursor-default"
                    }`}
                  >
                    <div className="flex items-center gap-2.5">
                      {hasSubs ? (
                        isOpen ? (
                          <ChevronDown className="h-4 w-4 text-slate-400" />
                        ) : (
                          <ChevronRight className="h-4 w-4 text-slate-400" />
                        )
                      ) : (
                        <span className="w-4" />
                      )}
                      <div>
                        <div className="text-sm font-medium text-slate-900">{cat.category}</div>
                        <div className="text-xs text-slate-500">
                          {cat.item_count} item(s) · Deductible:{" "}
                          <span className="text-emerald-700 font-mono-num">
                            {formatCurrency(cat.deductible_spent)}
                          </span>
                        </div>
                      </div>
                    </div>
                    <div className="text-sm font-semibold text-slate-900 font-mono-num">
                      {formatCurrency(cat.total_spent)}
                    </div>
                  </button>

                  {isOpen && hasSubs && (
                    <div className="bg-slate-50/70 px-12 py-2 divide-y divide-slate-100 border-t border-slate-100">
                      {cat.subcategories.map((sub) => (
                        <div
                          key={sub.subcategory}
                          className="py-2 flex items-center justify-between text-xs"
                        >
                          <span className="text-slate-700 font-medium">{sub.subcategory}</span>
                          <span className="text-slate-500 font-mono-num">
                            {formatCurrency(sub.total_spent)} ({sub.item_count})
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
