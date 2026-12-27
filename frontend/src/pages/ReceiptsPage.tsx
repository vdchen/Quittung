import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Search, Trash2, Upload, X } from "lucide-react";
import { useRef, useState } from "react";
import { receiptsApi } from "../lib/api";
import { formatCurrency, formatDate } from "../lib/format";
import {
  DEDUCTION_TYPES,
  GROCERY_SUBCATEGORIES,
  TOP_LEVEL_CATEGORIES,
  type LineItem,
  type Receipt,
} from "../types/api";

export default function ReceiptsPage() {
  const qc = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [deductibleOnly, setDeductibleOnly] = useState<string>("");
  const [selectedReceiptId, setSelectedReceiptId] = useState<number | null>(null);
  const [uploadStatus, setUploadStatus] = useState<string | null>(null);

  const { data, isLoading } = useQuery({
    queryKey: ["receipts", search, category, deductibleOnly],
    queryFn: () =>
      receiptsApi.list({
        search: search || undefined,
        category: category || undefined,
        deductible_only:
          deductibleOnly === "true"
            ? true
            : deductibleOnly === "false"
              ? false
              : undefined,
      }),
  });

  const selectedReceipt: Receipt | null =
    data?.items.find((r) => r.id === selectedReceiptId) ?? null;

  const updateItemMutation = useMutation({
    mutationFn: ({
      receiptId,
      itemId,
      payload,
    }: {
      receiptId: number;
      itemId: number;
      payload: Parameters<typeof receiptsApi.updateItem>[2];
    }) => receiptsApi.updateItem(receiptId, itemId, payload),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["receipts"] });
      void qc.invalidateQueries({ queryKey: ["analytics"] });
      void qc.invalidateQueries({ queryKey: ["tax-summary"] });
    },
  });

  const deleteReceiptMutation = useMutation({
    mutationFn: (id: number) => receiptsApi.delete(id),
    onSuccess: () => {
      setSelectedReceiptId(null);
      void qc.invalidateQueries({ queryKey: ["receipts"] });
      void qc.invalidateQueries({ queryKey: ["analytics"] });
      void qc.invalidateQueries({ queryKey: ["tax-summary"] });
    },
  });

  const handleUploadFile = async (file: File) => {
    setUploadStatus("Uploading receipt...");
    try {
      const { task_id } = await receiptsApi.upload(file);
      setUploadStatus("Extracting items & VAT with Gemini...");

      for (let attempt = 0; attempt < 25; attempt++) {
        await new Promise((res) => setTimeout(res, 1500));
        const st = await receiptsApi.uploadStatus(task_id);
        if (st.status === "SUCCESS") {
          const outcome = st.result?.status;
          setUploadStatus(
            outcome === "duplicate"
              ? "Duplicate receipt detected — already saved."
              : "Receipt extracted and saved successfully.",
          );
          void qc.invalidateQueries({ queryKey: ["receipts"] });
          void qc.invalidateQueries({ queryKey: ["analytics"] });
          void qc.invalidateQueries({ queryKey: ["tax-summary"] });
          return;
        }
        if (st.status === "FAILURE") {
          setUploadStatus(st.error ?? "Extraction failed.");
          return;
        }
      }
      setUploadStatus("Still processing in background — refresh shortly.");
    } catch (err) {
      setUploadStatus(err instanceof Error ? err.message : "Upload failed");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            Receipts
          </h1>
          <p className="text-sm text-slate-500 mt-0.5">
            Upload Belege, filter by tax status, and edit line-item categories inline.
          </p>
        </div>

        <div>
          <input
            ref={fileInputRef}
            type="file"
            accept="application/pdf,image/jpeg,image/png,image/webp,image/heic,image/heif"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void handleUploadFile(f);
              e.target.value = "";
            }}
          />
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-slate-900 text-white text-sm font-medium hover:bg-slate-800 transition-colors cursor-pointer"
          >
            <Upload className="h-4 w-4" />
            <span>Upload receipt</span>
          </button>
        </div>
      </div>

      {uploadStatus && (
        <div className="px-4 py-2.5 rounded-lg bg-slate-100 border border-slate-200 text-sm text-slate-700 flex items-center justify-between">
          <span>{uploadStatus}</span>
          <button
            type="button"
            onClick={() => setUploadStatus(null)}
            aria-label="Dismiss upload status"
            className="text-slate-400 hover:text-slate-700 cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* Filter Bar */}
      <div className="flex flex-wrap gap-3 bg-white border border-slate-200 rounded-xl p-4">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search merchant, item, or Bon-Nr..."
            className="w-full pl-9 pr-3 py-2 text-sm rounded-lg border border-slate-200 focus:outline-none focus:ring-2 focus:ring-slate-900/15"
          />
        </div>

        <select
          value={category}
          onChange={(e) => setCategory(e.target.value)}
          aria-label="Filter by category"
          className="px-3 py-2 text-sm rounded-lg border border-slate-200 bg-white"
        >
          <option value="">All categories</option>
          {TOP_LEVEL_CATEGORIES.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>

        <select
          value={deductibleOnly}
          onChange={(e) => setDeductibleOnly(e.target.value)}
          aria-label="Filter by tax status"
          className="px-3 py-2 text-sm rounded-lg border border-slate-200 bg-white"
        >
          <option value="">All tax statuses</option>
          <option value="true">Refundable (Deductible)</option>
          <option value="false">Personal only</option>
        </select>
      </div>

      {/* Receipts Table */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 border-b border-slate-200 text-xs font-medium text-slate-500 uppercase tracking-wide">
            <tr>
              <th className="px-5 py-3">Date</th>
              <th className="px-5 py-3">Merchant</th>
              <th className="px-5 py-3">Payment</th>
              <th className="px-5 py-3">Tax Status</th>
              <th className="px-5 py-3 text-right">Total</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {isLoading ? (
              <tr>
                <td colSpan={5} className="px-5 py-10 text-center text-slate-400">
                  Loading receipts...
                </td>
              </tr>
            ) : (data?.items ?? []).length === 0 ? (
              <tr>
                <td colSpan={5} className="px-5 py-10 text-center text-slate-400">
                  No receipts match your filters.
                </td>
              </tr>
            ) : (
              data!.items.map((r) => {
                const hasDeductible = r.items.some((i) => i.is_tax_deductible);
                return (
                  <tr
                    key={r.id}
                    onClick={() => setSelectedReceiptId(r.id)}
                    className="hover:bg-slate-50 cursor-pointer transition-colors"
                  >
                    <td className="px-5 py-3.5 text-slate-600 font-mono-num">
                      {formatDate(r.date)}
                    </td>
                    <td className="px-5 py-3.5 font-medium text-slate-900">
                      <div>{r.merchant_name || "Unknown Merchant"}</div>
                      <div className="text-xs text-slate-400 font-normal">
                        {r.items.length} item(s)
                        {r.receipt_number ? ` · ${r.receipt_number}` : ""}
                      </div>
                    </td>
                    <td className="px-5 py-3.5 text-slate-600 capitalize">
                      {r.payment_method.replace("_", " ")}
                    </td>
                    <td className="px-5 py-3.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {hasDeductible ? (
                          <span className="inline-flex px-2 py-0.5 rounded-md text-xs font-medium bg-emerald-50 text-emerald-700">
                            Deductible
                          </span>
                        ) : (
                          <span className="inline-flex px-2 py-0.5 rounded-md text-xs font-medium bg-slate-100 text-slate-600">
                            Personal
                          </span>
                        )}
                        {r.needs_beleg_retention_hint && (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-xs font-medium bg-amber-50 text-amber-800">
                            <AlertTriangle className="h-3 w-3" />
                            Keep original
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-5 py-3.5 text-right font-semibold text-slate-900 font-mono-num">
                      {formatCurrency(r.total_amount, r.currency)}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Receipt Detail & Inline Line-Item Editor Drawer */}
      {selectedReceipt && (
        <div
          className="fixed inset-0 z-50 flex justify-end bg-slate-900/30"
          onClick={() => setSelectedReceiptId(null)}
        >
          <div
            className="w-full max-w-2xl bg-white h-full overflow-y-auto p-6 shadow-xl border-l border-slate-200 flex flex-col"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between border-b border-slate-100 pb-4">
              <div>
                <h2 className="text-lg font-semibold text-slate-900">
                  {selectedReceipt.merchant_name || "Receipt Detail"}
                </h2>
                <p className="text-xs text-slate-500 mt-0.5">
                  {formatDate(selectedReceipt.date)} ·{" "}
                  {selectedReceipt.payment_method.replace("_", " ")}
                  {selectedReceipt.merchant_vat_id
                    ? ` · USt-IdNr: ${selectedReceipt.merchant_vat_id}`
                    : ""}
                </p>
              </div>
              <button
                type="button"
                aria-label="Close drawer"
                onClick={() => setSelectedReceiptId(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-700 cursor-pointer"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {selectedReceipt.needs_beleg_retention_hint && (
              <div className="mt-4 px-4 py-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-900 flex items-start gap-2.5">
                <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-amber-700" />
                <div>
                  <strong>Belegvorhaltepflicht:</strong> Original uploaded files are purged after
                  24h to keep cloud storage lean. Please keep the original paper or email invoice
                  for this expense in case the Finanzamt requests proof.
                </div>
              </div>
            )}

            <div className="mt-5 grid grid-cols-3 gap-3 text-center">
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
                <div className="text-[11px] text-slate-500 uppercase">Total Gross</div>
                <div className="text-sm font-semibold font-mono-num text-slate-900">
                  {formatCurrency(selectedReceipt.total_amount, selectedReceipt.currency)}
                </div>
              </div>
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
                <div className="text-[11px] text-slate-500 uppercase">Net</div>
                <div className="text-sm font-semibold font-mono-num text-slate-900">
                  {selectedReceipt.total_net
                    ? formatCurrency(selectedReceipt.total_net, selectedReceipt.currency)
                    : "—"}
                </div>
              </div>
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
                <div className="text-[11px] text-slate-500 uppercase">VAT (MwSt)</div>
                <div className="text-sm font-semibold font-mono-num text-slate-900">
                  {selectedReceipt.total_tax
                    ? formatCurrency(selectedReceipt.total_tax, selectedReceipt.currency)
                    : "—"}
                </div>
              </div>
            </div>

            <div className="mt-6 flex-1">
              <h3 className="text-sm font-semibold text-slate-900 mb-3">
                Line Items (inline editable)
              </h3>
              <div className="space-y-3">
                {selectedReceipt.items.map((item: LineItem) => (
                  <div
                    key={item.id}
                    className="p-3.5 rounded-xl border border-slate-200 bg-white space-y-2.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-medium text-slate-900">{item.name}</span>
                      <span className="text-sm font-semibold font-mono-num text-slate-900">
                        {formatCurrency(item.price, selectedReceipt.currency)}
                      </span>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                      <select
                        aria-label={`Category for ${item.name}`}
                        value={item.category ?? "Other"}
                        onChange={(e) =>
                          updateItemMutation.mutate({
                            receiptId: selectedReceipt.id,
                            itemId: item.id,
                            payload: {
                              category: e.target.value,
                              subcategory: e.target.value === "Groceries" ? "Other" : null,
                            },
                          })
                        }
                        className="px-2.5 py-1.5 text-xs rounded-lg border border-slate-200 bg-white"
                      >
                        {TOP_LEVEL_CATEGORIES.map((c) => (
                          <option key={c} value={c}>
                            {c}
                          </option>
                        ))}
                      </select>

                      {item.category === "Groceries" ? (
                        <select
                          aria-label={`Subcategory for ${item.name}`}
                          value={item.subcategory ?? "Other"}
                          onChange={(e) =>
                            updateItemMutation.mutate({
                              receiptId: selectedReceipt.id,
                              itemId: item.id,
                              payload: { subcategory: e.target.value },
                            })
                          }
                          className="px-2.5 py-1.5 text-xs rounded-lg border border-slate-200 bg-white"
                        >
                          {GROCERY_SUBCATEGORIES.map((s) => (
                            <option key={s} value={s}>
                              {s}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <select
                          aria-label={`Deduction type for ${item.name}`}
                          value={item.deduction_type}
                          onChange={(e) =>
                            updateItemMutation.mutate({
                              receiptId: selectedReceipt.id,
                              itemId: item.id,
                              payload: {
                                deduction_type: e.target.value,
                                is_tax_deductible: e.target.value !== "none",
                              },
                            })
                          }
                          className="px-2.5 py-1.5 text-xs rounded-lg border border-slate-200 bg-white"
                        >
                          {DEDUCTION_TYPES.map((d) => (
                            <option key={d.value} value={d.value}>
                              {d.label}
                            </option>
                          ))}
                        </select>
                      )}

                      <label className="inline-flex items-center gap-2 text-xs text-slate-700 px-2">
                        <input
                          type="checkbox"
                          checked={item.is_tax_deductible}
                          onChange={(e) =>
                            updateItemMutation.mutate({
                              receiptId: selectedReceipt.id,
                              itemId: item.id,
                              payload: { is_tax_deductible: e.target.checked },
                            })
                          }
                          className="rounded border-slate-300 text-emerald-600 focus:ring-emerald-500"
                        />
                        <span>Tax-deductible</span>
                      </label>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="pt-4 mt-6 border-t border-slate-100 flex justify-between">
              <button
                type="button"
                onClick={() => deleteReceiptMutation.mutate(selectedReceipt.id)}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-medium text-rose-700 border border-rose-200 hover:bg-rose-50 cursor-pointer"
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span>Delete receipt</span>
              </button>
              <button
                type="button"
                onClick={() => setSelectedReceiptId(null)}
                className="px-4 py-2 rounded-lg bg-slate-900 text-white text-xs font-medium hover:bg-slate-800 cursor-pointer"
              >
                Done
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
