import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Check, Download, FileSpreadsheet, FileText, GitBranch, Printer, Search, X } from "lucide-react";
import { api, downloadAuthorizedFile, getApiErrorMessage } from "@/api/client";
import { AssetStatusBadge, LifecycleStageBadge } from "@/components/StatusBadge";
import { Button, Card, Input, Modal, PageHeader, Select, Textarea } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { formatDate } from "@/lib/utils";
import type { Asset } from "@/types";

interface PendingApproval {
  id: number;
  asset_id: string;
  asset_name: string;
  previous_stage?: string | null;
  new_stage: string;
  actor_name: string;
  remarks?: string | null;
  event_at: string;
}

interface LifecycleResponse {
  items: Asset[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  stage_counts: Record<string, number>;
  pending_approvals: PendingApproval[];
}

const ALL_STAGES = [
  "PLANNED",
  "PROCUREMENT_REQUESTED",
  "PROCURED",
  "RECEIVED",
  "IN_STORE",
  "ASSIGNED",
  "WORKING",
  "UNDER_REPAIR",
  "DAMAGED",
  "RETIRED",
  "DISPOSED",
  "LOST",
];

export function LifecyclePage() {
  const { hasRole } = useAuth();
  const isAdmin = hasRole("ADMIN");
  const canTransition = hasRole("ADMIN", "STORE_KEEPER", "TECHNICIAN");

  const [data, setData] = useState<LifecycleResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [stageFilter, setStageFilter] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [notice, setNotice] = useState("");

  // Transition Modal
  const [targetAsset, setTargetAsset] = useState<Asset | null>(null);
  const [newStage, setNewStage] = useState("IN_STORE");
  const [remarks, setRemarks] = useState("");
  const [refNo, setRefNo] = useState("");
  const [dispMethod, setDispMethod] = useState("CERTIFIED_EWASTE_RECYCLER");
  const [dispVendor, setDispVendor] = useState("");
  const [err, setErr] = useState("");

  const fetchLifecycle = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.get<LifecycleResponse>("/lifecycle/assets", {
        params: {
          lifecycle_stage: stageFilter || undefined,
          search: search || undefined,
          page,
          page_size: 20,
        },
      });
      setData(res.data);
    } finally {
      setLoading(false);
    }
  }, [stageFilter, search, page]);

  useEffect(() => {
    fetchLifecycle();
  }, [fetchLifecycle]);

  const handleDecision = async (evId: number, action: "APPROVE" | "REJECT") => {
    await api.post(`/lifecycle/requests/${evId}/decision`, { action });
    setNotice(`Lifecycle approval request ${action.toLowerCase()}d.`);
    fetchLifecycle();
  };

  const handleTransition = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!targetAsset) return;
    setErr("");
    try {
      const res = await api.post(`/lifecycle/assets/${targetAsset.asset_id}/transition`, {
        new_stage: newStage,
        remarks,
        reference_number: refNo || null,
        disposal_method: newStage === "DISPOSED" ? dispMethod : null,
        disposal_vendor: newStage === "DISPOSED" ? dispVendor || null : null,
        final_disposition_ref: newStage === "DISPOSED" ? refNo || null : null,
      });
      setTargetAsset(null);
      setRemarks("");
      setRefNo("");
      setNotice(res.data.message);
      fetchLifecycle();
    } catch (e2) {
      setErr(getApiErrorMessage(e2, "Lifecycle transition failed"));
    }
  };

  const handleExport = async (fmt: "csv" | "xlsx" | "pdf") => {
    const params = new URLSearchParams({ format: fmt });
    if (stageFilter) params.set("lifecycle_stage", stageFilter);
    await downloadAuthorizedFile(`/api/lifecycle/export?${params.toString()}`, `cmrl_lifecycle.${fmt}`);
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Asset Lifecycle & Procurement-to-Disposal"
        subtitle="Explicit 12-stage lifecycle governance from Planned & Procurement through Commissioning, Retirement & Certified Disposal"
        actions={
          <>
            <Button variant="outline" size="sm" onClick={() => handleExport("csv")}>
              <Download className="h-3.5 w-3.5" /> CSV
            </Button>
            <Button variant="outline" size="sm" onClick={() => handleExport("xlsx")}>
              <FileSpreadsheet className="h-3.5 w-3.5" /> Excel
            </Button>
            <Button variant="outline" size="sm" onClick={() => handleExport("pdf")}>
              <FileText className="h-3.5 w-3.5" /> PDF
            </Button>
          </>
        }
      />

      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200">
          {notice}
        </div>
      )}

      {/* Stage Pipeline Summary Chips */}
      {data && (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-6">
          {ALL_STAGES.map((st) => (
            <button
              key={st}
              onClick={() => {
                setStageFilter((cur) => (cur === st ? "" : st));
                setPage(1);
              }}
              className={`rounded-xl border p-3 text-left transition-all ${
                stageFilter === st
                  ? "border-[#0066B3] bg-sky-50/70 dark:bg-sky-950/30"
                  : "border-slate-200 bg-white hover:border-slate-300 dark:border-slate-800 dark:bg-slate-900"
              }`}
            >
              <p className="truncate text-[10px] font-bold uppercase tracking-wider text-slate-500">
                {st.replace(/_/g, " ")}
              </p>
              <p className="mt-1 font-mono text-xl font-bold text-slate-900 dark:text-slate-100">
                {data.stage_counts[st] ?? 0}
              </p>
            </button>
          ))}
        </div>
      )}

      {/* Pending Retirement / Disposal Approvals */}
      {data && data.pending_approvals.length > 0 && (
        <Card className="border-amber-300 bg-amber-50/40 p-4 dark:border-amber-800 dark:bg-amber-950/20">
          <h3 className="mb-3 text-xs font-bold uppercase tracking-wider text-amber-800 dark:text-amber-300">
            Pending Retirement &amp; Disposal Approvals ({data.pending_approvals.length})
          </h3>
          <div className="space-y-2">
            {data.pending_approvals.map((p) => (
              <div key={p.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-white p-3 text-xs dark:border-amber-900 dark:bg-slate-900">
                <div>
                  <Link to={`/assets/${p.asset_id}`} className="font-mono font-bold text-[#0066B3] hover:underline">
                    {p.asset_id}
                  </Link>{" "}
                  — <strong>{p.asset_name}</strong>
                  <p className="mt-0.5 text-slate-500">
                    {p.previous_stage} &rarr; <strong>{p.new_stage}</strong> • Requested by {p.actor_name} • {p.remarks}
                  </p>
                </div>
                {isAdmin && (
                  <div className="flex gap-1.5">
                    <Button size="sm" variant="secondary" onClick={() => handleDecision(p.id, "APPROVE")}>
                      <Check className="h-3.5 w-3.5" /> Approve
                    </Button>
                    <Button size="sm" variant="danger" onClick={() => handleDecision(p.id, "REJECT")}>
                      <X className="h-3.5 w-3.5" /> Reject
                    </Button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* Filters */}
      <Card className="p-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="relative sm:col-span-2">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <Input
              value={search}
              onChange={(e) => { setSearch(e.target.value); setPage(1); }}
              placeholder="Search Asset ID, PO Ref, Requisition #, Disposition Ref..."
              className="pl-9"
            />
          </div>
          <Select value={stageFilter} onChange={(e) => { setStageFilter(e.target.value); setPage(1); }}>
            <option value="">All Lifecycle Stages</option>
            {ALL_STAGES.map((st) => (
              <option key={st} value={st}>{st.replace(/_/g, " ")}</option>
            ))}
          </Select>
        </div>
      </Card>

      {/* Asset Lifecycle Table */}
      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 font-semibold uppercase text-slate-500 dark:border-slate-800 dark:bg-slate-950">
              <tr>
                <th className="px-4 py-3">Asset</th>
                <th className="px-4 py-3">Lifecycle Stage</th>
                <th className="px-4 py-3">Op. Status</th>
                <th className="px-4 py-3">PO / Req Ref</th>
                <th className="px-4 py-3">Received / Commissioned</th>
                <th className="px-4 py-3">Disposal / Ref</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {loading ? (
                <tr><td colSpan={7} className="px-4 py-10 text-center text-slate-500">Loading lifecycle register...</td></tr>
              ) : !data || data.items.length === 0 ? (
                <tr><td colSpan={7} className="px-4 py-10 text-center text-slate-500">No assets match filter.</td></tr>
              ) : (
                data.items.map((a) => (
                  <tr key={a.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                    <td className="px-4 py-3">
                      <Link to={`/assets/${a.asset_id}`} className="font-mono font-bold text-[#0066B3] hover:underline dark:text-sky-400">
                        {a.asset_id}
                      </Link>
                      <span className="block font-medium text-slate-800 dark:text-slate-200">{a.name}</span>
                    </td>
                    <td className="px-4 py-3"><LifecycleStageBadge stage={a.lifecycle_stage} /></td>
                    <td className="px-4 py-3"><AssetStatusBadge status={a.status} /></td>
                    <td className="px-4 py-3 font-mono">{a.purchase_order_ref || a.requisition_number || "—"}</td>
                    <td className="px-4 py-3">{formatDate(a.received_date)} / {formatDate(a.commissioning_date)}</td>
                    <td className="px-4 py-3">{a.disposal_method || a.final_disposition_ref || "—"}</td>
                    <td className="px-4 py-3 text-right">
                      <div className="inline-flex gap-1">
                        <Button
                          size="sm"
                          variant="outline"
                          title="Disposition Certificate PDF"
                          onClick={() =>
                            downloadAuthorizedFile(
                              `/api/lifecycle/assets/${a.asset_id}/disposition-certificate?format=pdf`,
                              `${a.asset_id}_disposition_certificate.pdf`
                            )
                          }
                        >
                          <Printer className="h-3.5 w-3.5" />
                        </Button>
                        {canTransition && a.lifecycle_stage !== "DISPOSED" && a.lifecycle_stage !== "LOST" && (
                          <Button
                            size="sm"
                            onClick={() => {
                              setTargetAsset(a);
                              setNewStage(a.lifecycle_stage || "IN_STORE");
                              setErr("");
                            }}
                          >
                            <GitBranch className="h-3.5 w-3.5" /> Transition
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </Card>

      {/* Transition Modal */}
      <Modal open={!!targetAsset} onClose={() => setTargetAsset(null)} title={targetAsset ? `Lifecycle Transition — ${targetAsset.asset_id}` : ""}>
        {targetAsset && (
          <form onSubmit={handleTransition} className="space-y-3">
            {err && <div className="rounded bg-red-50 p-2 text-xs text-red-700">{err}</div>}
            <p className="text-xs text-slate-500">Current Stage: <strong>{targetAsset.lifecycle_stage}</strong></p>
            <div>
              <label className="mb-1 block text-xs font-semibold">Next Stage *</label>
              <Select value={newStage} onChange={(e) => setNewStage(e.target.value)}>
                {ALL_STAGES.map((st) => (
                  <option key={st} value={st}>{st.replace(/_/g, " ")}</option>
                ))}
              </Select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">PO / Disposition Reference</label>
              <Input value={refNo} onChange={(e) => setRefNo(e.target.value)} />
            </div>
            {newStage === "DISPOSED" && (
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-semibold">Disposal Method</label>
                  <Input value={dispMethod} onChange={(e) => setDispMethod(e.target.value)} />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold">Disposal Vendor</label>
                  <Input value={dispVendor} onChange={(e) => setDispVendor(e.target.value)} />
                </div>
              </div>
            )}
            <div>
              <label className="mb-1 block text-xs font-semibold">Remarks / Reason *</label>
              <Textarea required rows={3} value={remarks} onChange={(e) => setRemarks(e.target.value)} />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="outline" onClick={() => setTargetAsset(null)}>Cancel</Button>
              <Button type="submit">Execute Transition</Button>
            </div>
          </form>
        )}
      </Modal>
    </div>
  );
}
