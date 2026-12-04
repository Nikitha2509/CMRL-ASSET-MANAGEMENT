import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Download, Edit3, FileSpreadsheet, FileText, Search, ShoppingCart, SlidersHorizontal } from "lucide-react";
import { api, downloadAuthorizedFile, getApiErrorMessage } from "@/api/client";
import { Button, Card, Input, Modal, PageHeader, Select, Textarea } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { cn, formatCurrencyINR, formatDate } from "@/lib/utils";
import type { Category, ReplacementAnalysisItem } from "@/types";

interface ReplacementResponse {
  items: ReplacementAnalysisItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  rules: Record<string, number>;
  summary: {
    total_analyzed: number;
    critical_count: number;
    high_count: number;
    replace_now_count: number;
    plan_replacement_count: number;
    economically_unfavorable_count: number;
    estimated_replacement_capex: number;
    projected_replacement_capex: number;
  };
}

export function ReplacementPage() {
  const { hasRole } = useAuth();
  const canEditCost = hasRole("ADMIN", "FINANCE", "STORE_KEEPER");
  const canEditRules = hasRole("ADMIN", "FINANCE");

  const [data, setData] = useState<ReplacementResponse | null>(null);
  const [categories, setCategories] = useState<Category[]>([]);
  const [loading, setLoading] = useState(true);
  const [priority, setPriority] = useState("");
  const [recommendation, setRecommendation] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [search, setSearch] = useState("");
  const [notice, setNotice] = useState("");

  // Override Modal
  const [overrideTarget, setOverrideTarget] = useState<ReplacementAnalysisItem | null>(null);
  const [ovrCost, setOvrCost] = useState("");
  const [ovrLife, setOvrLife] = useState("");
  const [ovrNotes, setOvrNotes] = useState("");
  const [ovrErr, setOvrErr] = useState("");

  // Requisition Confirmation Modal
  const [reqTarget, setReqTarget] = useState<ReplacementAnalysisItem | null>(null);
  const [reqRemarks, setReqRemarks] = useState("");

  // Rules Settings Modal
  const [rulesOpen, setRulesOpen] = useState(false);
  const [rulesForm, setRulesForm] = useState<Record<string, string>>({});

  const fetchAnalysis = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.get<ReplacementResponse>("/replacement/analysis", {
        params: {
          priority: priority || undefined,
          recommendation: recommendation || undefined,
          category_id: categoryId || undefined,
          search: search || undefined,
          page_size: 100,
        },
      });
      setData(res.data);
      const rMap: Record<string, string> = {};
      Object.entries(res.data.rules || {}).forEach(([k, v]) => {
        rMap[k] = String(v);
      });
      setRulesForm(rMap);
    } finally {
      setLoading(false);
    }
  }, [priority, recommendation, categoryId, search]);

  useEffect(() => {
    fetchAnalysis();
  }, [fetchAnalysis]);

  useEffect(() => {
    api.get<Category[]>("/master/categories").then((r) => setCategories(r.data));
  }, []);

  const handleSaveOverride = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!overrideTarget) return;
    setOvrErr("");
    try {
      await api.put(`/replacement/assets/${overrideTarget.asset_id}/override`, {
        replacement_cost_override: ovrCost ? Number(ovrCost) : null,
        useful_life_years: ovrLife ? Number(ovrLife) : null,
        replacement_notes: ovrNotes || null,
      });
      setOverrideTarget(null);
      setNotice(`Updated replacement cost estimation override for ${overrideTarget.asset_id}.`);
      fetchAnalysis();
    } catch (err) {
      setOvrErr(getApiErrorMessage(err, "Failed to update override"));
    }
  };

  const handleConfirmRequisition = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reqTarget) return;
    const res = await api.post(`/replacement/assets/${reqTarget.asset_id}/requisition`, {
      remarks: reqRemarks || `One-click replacement requisition for ${reqTarget.asset_id}`,
    });
    setReqTarget(null);
    setReqRemarks("");
    setNotice(res.data.message);
    fetchAnalysis();
  };

  const handleSaveRules = async (e: React.FormEvent) => {
    e.preventDefault();
    await api.put("/replacement/settings", {
      max_repair_cost_ratio_pct: Number(rulesForm.max_repair_cost_ratio_pct || 60),
      annual_repair_threshold_pct: Number(rulesForm.annual_repair_threshold_pct || 35),
      max_unplanned_repairs: Number(rulesForm.max_unplanned_repairs || 4),
      max_downtime_hours: Number(rulesForm.max_downtime_hours || 72),
      default_useful_life_years: Number(rulesForm.default_useful_life_years || 5),
      inflation_rate_pct: Number(rulesForm.inflation_rate_pct || 8),
      high_cost_maintenance_alert_inr: Number(rulesForm.high_cost_maintenance_alert_inr || 25000),
    });
    setRulesOpen(false);
    setNotice("Replacement cost estimation threshold rules updated.");
    fetchAnalysis();
  };

  const handleExport = async (fmt: "csv" | "xlsx" | "pdf") => {
    const params = new URLSearchParams({ format: fmt });
    if (priority) params.set("priority", priority);
    if (categoryId) params.set("category_id", categoryId);
    await downloadAuthorizedFile(`/api/replacement/export?${params.toString()}`, `cmrl_replacement_analysis.${fmt}`);
  };

  const s = data?.summary;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Automated Replacement Cost Estimation"
        subtitle="Rule-based repair-vs-replacement scoring, useful-life tracking, priority ranking, and one-click replacement requisitions"
        actions={
          <>
            {canEditRules && (
              <Button variant="outline" size="sm" onClick={() => setRulesOpen(true)}>
                <SlidersHorizontal className="h-3.5 w-3.5" /> Configure Rules
              </Button>
            )}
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

      {/* Summary KPIs */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">Critical Priority</p>
          <p className="mt-1 text-2xl font-bold text-red-600">{s?.critical_count ?? "—"}</p>
        </Card>
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">High Priority</p>
          <p className="mt-1 text-2xl font-bold text-amber-600">{s?.high_count ?? "—"}</p>
        </Card>
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">Economically Unfavorable</p>
          <p className="mt-1 text-2xl font-bold text-rose-600">{s?.economically_unfavorable_count ?? "—"}</p>
        </Card>
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">Est. Replacement Capex</p>
          <p className="mt-1 text-2xl font-bold text-[#0066B3]">
            {s ? formatCurrencyINR(s.estimated_replacement_capex) : "—"}
          </p>
        </Card>
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">Projected Capex</p>
          <p className="mt-1 text-2xl font-bold text-slate-900 dark:text-slate-100">
            {s ? formatCurrencyINR(s.projected_replacement_capex) : "—"}
          </p>
        </Card>
      </div>

      {/* Filters */}
      <Card className="p-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search Asset ID or name..."
              className="pl-9"
            />
          </div>
          <Select value={priority} onChange={(e) => setPriority(e.target.value)}>
            <option value="">All Priorities</option>
            <option value="CRITICAL">CRITICAL</option>
            <option value="HIGH">HIGH</option>
            <option value="MEDIUM">MEDIUM</option>
            <option value="LOW">LOW</option>
            <option value="NONE">NONE</option>
          </Select>
          <Select value={recommendation} onChange={(e) => setRecommendation(e.target.value)}>
            <option value="">All Recommendations</option>
            <option value="REPLACE_NOW">Replace Now</option>
            <option value="PLAN_REPLACEMENT">Plan Replacement</option>
            <option value="MONITOR">Monitor</option>
            <option value="RETAIN">Retain</option>
          </Select>
          <Select value={categoryId} onChange={(e) => setCategoryId(e.target.value)}>
            <option value="">All Categories</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </Select>
        </div>
      </Card>

      {/* Priority Ranking Table */}
      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 font-semibold uppercase text-slate-500 dark:border-slate-800 dark:bg-slate-950">
              <tr>
                <th className="px-4 py-3">Asset</th>
                <th className="px-4 py-3">Purchase / Repl. Cost</th>
                <th className="px-4 py-3">Maint / Ratio</th>
                <th className="px-4 py-3">Age / Rem Life</th>
                <th className="px-4 py-3">Downtime / Repairs</th>
                <th className="px-4 py-3">Evidence &amp; Rules</th>
                <th className="px-4 py-3">Priority &amp; Action</th>
                {canEditCost && <th className="px-4 py-3 text-right">Actions</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {loading ? (
                <tr><td colSpan={8} className="px-4 py-10 text-center text-slate-500">Analyzing replacement candidates...</td></tr>
              ) : !data || data.items.length === 0 ? (
                <tr><td colSpan={8} className="px-4 py-10 text-center text-slate-500">No matching assets.</td></tr>
              ) : (
                data.items.map((r) => (
                  <tr key={r.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                    <td className="px-4 py-3">
                      <Link to={`/assets/${r.asset_id}`} className="font-mono font-bold text-[#0066B3] hover:underline dark:text-sky-400">
                        {r.asset_id}
                      </Link>
                      <span className="block font-medium text-slate-900 dark:text-slate-100">{r.name}</span>
                      <span className="text-[10px] text-slate-400">{r.location_name}</span>
                    </td>
                    <td className="px-4 py-3 font-mono">
                      <span>{formatCurrencyINR(r.purchase_cost)}</span>
                      <span className="block font-bold text-slate-900 dark:text-slate-100">
                        Repl: {formatCurrencyINR(r.current_replacement_cost)} {r.has_cost_override && "(Override)"}
                      </span>
                    </td>
                    <td className="px-4 py-3 font-mono">
                      <span>{formatCurrencyINR(r.accumulated_maintenance_cost)}</span>
                      <span className={cn("block font-bold", r.repair_vs_replacement_ratio_pct >= 50 ? "text-red-600" : "text-slate-500")}>
                        {r.repair_vs_replacement_ratio_pct}% of repl.
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <span>{r.asset_age_years}y old</span>
                      <span className={cn("block font-semibold", r.remaining_useful_life_years <= 0 ? "text-red-600" : "text-slate-500")}>
                        Rem: {r.remaining_useful_life_years}y
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <span>{r.downtime_hours}h</span>
                      <span className="block text-[11px] text-slate-400">{r.repair_count} repairs ({r.unplanned_repair_count} unpl.)</span>
                    </td>
                    <td className="px-4 py-3 max-w-xs">
                      {r.triggered_rules.length === 0 ? (
                        <span className="text-slate-400">Within healthy thresholds</span>
                      ) : (
                        <div className="space-y-0.5">
                          {r.triggered_rules.slice(0, 2).map((tr) => (
                            <p key={tr.code} className="text-[11px] text-amber-700 dark:text-amber-300">• {tr.label}</p>
                          ))}
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <span
                        className={cn(
                          "inline-flex rounded px-2 py-0.5 text-[10px] font-bold uppercase",
                          r.priority === "CRITICAL"
                            ? "bg-red-100 text-red-700"
                            : r.priority === "HIGH"
                              ? "bg-amber-100 text-amber-800"
                              : r.priority === "MEDIUM"
                                ? "bg-sky-100 text-sky-800"
                                : "bg-slate-100 text-slate-600"
                        )}
                      >
                        {r.priority} ({r.priority_score})
                      </span>
                      <span className="mt-1 block font-semibold">{r.recommendation.replace(/_/g, " ")}</span>
                      <span className="block text-[10px] text-slate-400">Target: {formatDate(r.proposed_replacement_date)}</span>
                    </td>
                    {canEditCost && (
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex gap-1">
                          <Button
                            size="sm"
                            variant="outline"
                            title="Override Replacement Cost"
                            onClick={() => {
                              setOverrideTarget(r);
                              setOvrCost(String(r.current_replacement_cost));
                              setOvrLife(String(r.useful_life_years));
                              setOvrNotes(r.replacement_notes || "");
                              setOvrErr("");
                            }}
                          >
                            <Edit3 className="h-3.5 w-3.5" />
                          </Button>
                          <Button
                            size="sm"
                            variant="secondary"
                            title="One-Click Replacement Requisition"
                            onClick={() => {
                              setReqTarget(r);
                              setReqRemarks(`Replacement requisition for ${r.asset_id} (${r.recommendation})`);
                            }}
                          >
                            <ShoppingCart className="h-3.5 w-3.5" /> Requisition
                          </Button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </Card>

      {/* Override Modal */}
      <Modal open={!!overrideTarget} onClose={() => setOverrideTarget(null)} title={overrideTarget ? `Cost Override — ${overrideTarget.asset_id}` : ""}>
        <form onSubmit={handleSaveOverride} className="space-y-3">
          {ovrErr && <div className="rounded bg-red-50 p-2 text-xs text-red-700">{ovrErr}</div>}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-semibold">Replacement Cost Override (INR)</label>
              <Input type="number" min={0} step="0.01" value={ovrCost} onChange={(e) => setOvrCost(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Useful Life (Years)</label>
              <Input type="number" min={1} max={50} value={ovrLife} onChange={(e) => setOvrLife(e.target.value)} />
            </div>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Justification Notes</label>
            <Textarea rows={2} value={ovrNotes} onChange={(e) => setOvrNotes(e.target.value)} />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setOverrideTarget(null)}>Cancel</Button>
            <Button type="submit">Confirm Cost Override</Button>
          </div>
        </form>
      </Modal>

      {/* Requisition Confirmation Modal */}
      <Modal open={!!reqTarget} onClose={() => setReqTarget(null)} title={reqTarget ? `Confirm Replacement Requisition — ${reqTarget.asset_id}` : ""}>
        {reqTarget && (
          <form onSubmit={handleConfirmRequisition} className="space-y-3">
            <p className="text-xs text-slate-600 dark:text-slate-300">
              Initiate procurement requisition for replacing <strong>{reqTarget.name}</strong> at estimated capex{" "}
              <strong>{formatCurrencyINR(reqTarget.current_replacement_cost)}</strong>?
            </p>
            <div>
              <label className="mb-1 block text-xs font-semibold">Requisition Justification *</label>
              <Textarea required rows={3} value={reqRemarks} onChange={(e) => setReqRemarks(e.target.value)} />
            </div>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setReqTarget(null)}>Cancel</Button>
              <Button type="submit" variant="secondary">Confirm Requisition</Button>
            </div>
          </form>
        )}
      </Modal>

      {/* Rules Modal */}
      <Modal open={rulesOpen} onClose={() => setRulesOpen(false)} title="Configure Replacement Threshold Rules">
        <form onSubmit={handleSaveRules} className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-semibold">Max Cumulative Repair Ratio (%)</label>
              <Input type="number" value={rulesForm.max_repair_cost_ratio_pct || "60"} onChange={(e) => setRulesForm((p) => ({ ...p, max_repair_cost_ratio_pct: e.target.value }))} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Annual Repair Spike Ratio (%)</label>
              <Input type="number" value={rulesForm.annual_repair_threshold_pct || "35"} onChange={(e) => setRulesForm((p) => ({ ...p, annual_repair_threshold_pct: e.target.value }))} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Max Unplanned Repairs</label>
              <Input type="number" value={rulesForm.max_unplanned_repairs || "4"} onChange={(e) => setRulesForm((p) => ({ ...p, max_unplanned_repairs: e.target.value }))} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Max Downtime (Hours)</label>
              <Input type="number" value={rulesForm.max_downtime_hours || "72"} onChange={(e) => setRulesForm((p) => ({ ...p, max_downtime_hours: e.target.value }))} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Default Useful Life (Years)</label>
              <Input type="number" value={rulesForm.default_useful_life_years || "5"} onChange={(e) => setRulesForm((p) => ({ ...p, default_useful_life_years: e.target.value }))} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Replacement Inflation (%/yr)</label>
              <Input type="number" step="0.1" value={rulesForm.inflation_rate_pct || "8"} onChange={(e) => setRulesForm((p) => ({ ...p, inflation_rate_pct: e.target.value }))} />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setRulesOpen(false)}>Cancel</Button>
            <Button type="submit">Save Threshold Rules</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
