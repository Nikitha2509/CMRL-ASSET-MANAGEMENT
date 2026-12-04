import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  CalendarClock,
  Download,
  FileSpreadsheet,
  FileText,
  Paperclip,
  Plus,
  Search,
} from "lucide-react";
import { api, downloadAuthorizedFile, getApiErrorMessage, resolveBackendUrl } from "@/api/client";
import { Button, Card, Input, Modal, PageHeader, Select, Textarea } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { formatCurrencyINR, formatDate, formatDateTime } from "@/lib/utils";
import type { Asset, ServiceEvent, Vendor } from "@/types";

interface ServiceListResponse {
  items: ServiceEvent[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  summary: {
    total_events: number;
    total_cost: number;
    total_downtime_hours: number;
    overdue_inspections: number;
    upcoming_30d: number;
  };
}

const EVENT_TYPES = [
  "INSPECTION",
  "PREVENTIVE_MAINTENANCE",
  "REPAIR",
  "COMPONENT_REPLACEMENT",
  "WARRANTY_CLAIM",
  "CLEANING",
  "CALIBRATION",
  "SOFTWARE_UPDATE",
  "DISPOSAL",
  "OTHER",
];

export function ServiceHistoryPage() {
  const { hasRole } = useAuth();
  const canCreate = hasRole("ADMIN", "TECHNICIAN", "STORE_KEEPER");

  const [data, setData] = useState<ServiceListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [eventType, setEventType] = useState("");
  const [overdueOnly, setOverdueOnly] = useState(false);
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [page, setPage] = useState(1);

  const [assets, setAssets] = useState<Asset[]>([]);
  const [vendors, setVendors] = useState<Vendor[]>([]);

  // Create Modal
  const [createOpen, setCreateOpen] = useState(false);
  const [assetCode, setAssetCode] = useState("");
  const [newType, setNewType] = useState("PREVENTIVE_MAINTENANCE");
  const [newTitle, setNewTitle] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newFindings, setNewFindings] = useState("");
  const [newActions, setNewActions] = useState("");
  const [newNextDate, setNewNextDate] = useState("");
  const [newResult, setNewResult] = useState("COMPLETED");
  const [newVendorId, setNewVendorId] = useState("");
  const [newLaborCost, setNewLaborCost] = useState("0");
  const [newPartsCost, setNewPartsCost] = useState("0");
  const [newDowntime, setNewDowntime] = useState("0");
  const [newFile, setNewFile] = useState<File | null>(null);
  const [formErr, setFormErr] = useState("");

  const fetchHistory = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.get<ServiceListResponse>("/service-history", {
        params: {
          search: search || undefined,
          event_type: eventType || undefined,
          overdue_only: overdueOnly || undefined,
          date_from: dateFrom || undefined,
          date_to: dateTo || undefined,
          page,
          page_size: 20,
        },
      });
      setData(res.data);
    } finally {
      setLoading(false);
    }
  }, [search, eventType, overdueOnly, dateFrom, dateTo, page]);

  useEffect(() => {
    fetchHistory();
  }, [fetchHistory]);

  useEffect(() => {
    Promise.all([
      api.get<{ items: Asset[] }>("/assets", { params: { page_size: 150 } }),
      api.get<Vendor[]>("/master/vendors"),
    ]).then(([aRes, vRes]) => {
      setAssets(aRes.data.items);
      setVendors(vRes.data);
    });
  }, []);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormErr("");
    try {
      const res = await api.post<ServiceEvent>("/service-history", {
        asset_code_or_id: assetCode,
        event_type: newType,
        title: newTitle,
        description: newDesc || null,
        findings: newFindings || null,
        actions_performed: newActions || null,
        next_service_date: newNextDate || null,
        work_result: newResult,
        vendor_id: newVendorId ? Number(newVendorId) : null,
        labor_cost: Number(newLaborCost || 0),
        parts_cost: Number(newPartsCost || 0),
        downtime_minutes: Number(newDowntime || 0),
      });
      if (newFile) {
        const fd = new FormData();
        fd.append("file", newFile);
        await api.post(`/service-history/${res.data.id}/attachments`, fd);
      }
      setCreateOpen(false);
      setNewTitle("");
      setNewDesc("");
      setNewFile(null);
      fetchHistory();
    } catch (err) {
      setFormErr(getApiErrorMessage(err, "Failed to log service event"));
    }
  };

  const handleExport = async (fmt: "csv" | "xlsx" | "pdf") => {
    const params = new URLSearchParams({ format: fmt });
    if (eventType) params.set("event_type", eventType);
    if (dateFrom) params.set("date_from", dateFrom);
    if (dateTo) params.set("date_to", dateTo);
    await downloadAuthorizedFile(`/api/service-history/export?${params.toString()}`, `cmrl_service_history.${fmt}`);
  };

  const s = data?.summary;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Comprehensive Service History"
        subtitle="Fleet-wide inspections, preventive maintenance, repairs, calibrations, warranty claims, and scheduled service tracking"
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
            {canCreate && (
              <Button size="sm" onClick={() => setCreateOpen(true)}>
                <Plus className="h-4 w-4" /> Log Service Event
              </Button>
            )}
          </>
        }
      />

      {/* Summary Cards */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">Total Service Events</p>
          <p className="mt-1 text-2xl font-bold text-[#0066B3]">{s?.total_events ?? "—"}</p>
        </Card>
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">Total Service Cost</p>
          <p className="mt-1 text-2xl font-bold text-slate-900 dark:text-slate-100">
            {s ? formatCurrencyINR(s.total_cost) : "—"}
          </p>
        </Card>
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">Cumulative Downtime</p>
          <p className="mt-1 text-2xl font-bold text-amber-600">{s ? `${s.total_downtime_hours}h` : "—"}</p>
        </Card>
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">Upcoming (30d)</p>
          <p className="mt-1 text-2xl font-bold text-emerald-600">{s?.upcoming_30d ?? "—"}</p>
        </Card>
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">Overdue Inspections</p>
          <p className="mt-1 text-2xl font-bold text-red-600">{s?.overdue_inspections ?? "—"}</p>
        </Card>
      </div>

      {/* Filters */}
      <Card className="p-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
          <div className="relative lg:col-span-2">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <Input
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              placeholder="Search service #, asset ID, findings..."
              className="pl-9"
            />
          </div>
          <Select value={eventType} onChange={(e) => { setEventType(e.target.value); setPage(1); }}>
            <option value="">All Event Types</option>
            {EVENT_TYPES.map((t) => (
              <option key={t} value={t}>{t.replace(/_/g, " ")}</option>
            ))}
          </Select>
          <Input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} title="From date" />
          <Input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} title="To date" />
          <label className="flex items-center gap-2 text-xs font-semibold">
            <input type="checkbox" checked={overdueOnly} onChange={(e) => { setOverdueOnly(e.target.checked); setPage(1); }} />
            Overdue Service Only
          </label>
        </div>
      </Card>

      {/* Table */}
      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 bg-slate-50 font-semibold uppercase text-slate-500 dark:border-slate-800 dark:bg-slate-950">
              <tr>
                <th className="px-4 py-3">Service #</th>
                <th className="px-4 py-3">Asset</th>
                <th className="px-4 py-3">Event Type &amp; Title</th>
                <th className="px-4 py-3">Technician / Vendor</th>
                <th className="px-4 py-3">Cost (INR)</th>
                <th className="px-4 py-3">Downtime</th>
                <th className="px-4 py-3">Next Service</th>
                <th className="px-4 py-3">Timestamp</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {loading ? (
                <tr>
                  <td colSpan={8} className="px-4 py-10 text-center text-slate-500">Loading service history...</td>
                </tr>
              ) : !data || data.items.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-10 text-center text-slate-500">No service records match current filters.</td>
                </tr>
              ) : (
                data.items.map((ev) => (
                  <tr key={ev.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                    <td className="px-4 py-3 font-mono font-bold text-[#0066B3] dark:text-sky-400">
                      {ev.service_number}
                      {ev.ticket_number && (
                        <span className="block text-[10px] text-amber-600">{ev.ticket_number}</span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <Link to={`/assets/${ev.asset_id}`} className="font-mono font-bold hover:underline">
                        {ev.asset_id}
                      </Link>
                      <span className="block text-slate-500">{ev.asset_name}</span>
                    </td>
                    <td className="px-4 py-3">
                      <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-bold uppercase dark:bg-slate-800">
                        {ev.event_type.replace(/_/g, " ")}
                      </span>
                      <p className="mt-1 font-semibold text-slate-900 dark:text-slate-100">{ev.title}</p>
                      {ev.attachments.length > 0 && (
                        <a
                          href={resolveBackendUrl(ev.attachments[0].url)}
                          target="_blank"
                          rel="noreferrer"
                          className="mt-1 inline-flex items-center gap-1 text-[10px] text-[#0066B3] hover:underline"
                        >
                          <Paperclip className="h-3 w-3" /> {ev.attachments.length} file(s)
                        </a>
                      )}
                    </td>
                    <td className="px-4 py-3">{ev.technician_name || ev.service_provider || ev.vendor_name || "Internal"}</td>
                    <td className="px-4 py-3 font-mono font-semibold">{formatCurrencyINR(ev.total_cost)}</td>
                    <td className="px-4 py-3">{ev.downtime_minutes} min</td>
                    <td className="px-4 py-3">
                      {ev.next_service_date ? (
                        <span className={ev.is_next_service_overdue ? "inline-flex items-center gap-1 font-bold text-red-600" : "inline-flex items-center gap-1"}>
                          {ev.is_next_service_overdue ? <AlertTriangle className="h-3 w-3" /> : <CalendarClock className="h-3 w-3 text-slate-400" />}
                          {formatDate(ev.next_service_date)}
                        </span>
                      ) : "—"}
                    </td>
                    <td className="px-4 py-3 text-slate-500">{formatDateTime(ev.event_timestamp)}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        {data && data.total_pages > 1 && (
          <div className="flex items-center justify-between border-t border-slate-200 px-4 py-3 text-xs dark:border-slate-800">
            <span>Page {data.page} of {data.total_pages} ({data.total} records)</span>
            <div className="flex gap-2">
              <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</Button>
              <Button size="sm" variant="outline" disabled={page >= data.total_pages} onClick={() => setPage((p) => p + 1)}>Next</Button>
            </div>
          </div>
        )}
      </Card>

      {/* Create Service Event Modal */}
      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Log Asset Service / Inspection Event" maxWidth="max-w-2xl">
        <form onSubmit={handleCreate} className="space-y-3">
          {formErr && <div className="rounded bg-red-50 p-2 text-xs text-red-700">{formErr}</div>}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-semibold">Asset *</label>
              <Select required value={assetCode} onChange={(e) => setAssetCode(e.target.value)}>
                <option value="">Select asset...</option>
                {assets.map((a) => (
                  <option key={a.id} value={a.asset_id}>{a.asset_id} — {a.name}</option>
                ))}
              </Select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Event Type *</label>
              <Select value={newType} onChange={(e) => setNewType(e.target.value)}>
                {EVENT_TYPES.map((t) => (
                  <option key={t} value={t}>{t.replace(/_/g, " ")}</option>
                ))}
              </Select>
            </div>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Title / Summary *</label>
            <Input required value={newTitle} onChange={(e) => setNewTitle(e.target.value)} placeholder="e.g. UPS Battery Load Test & Inspection" />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Description</label>
            <Textarea rows={2} value={newDesc} onChange={(e) => setNewDesc(e.target.value)} />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-semibold">Findings</label>
              <Textarea rows={2} value={newFindings} onChange={(e) => setNewFindings(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Actions Performed</label>
              <Textarea rows={2} value={newActions} onChange={(e) => setNewActions(e.target.value)} />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div>
              <label className="mb-1 block text-xs font-semibold">Labor Cost (INR)</label>
              <Input type="number" min={0} step="0.01" value={newLaborCost} onChange={(e) => setNewLaborCost(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Parts Cost (INR)</label>
              <Input type="number" min={0} step="0.01" value={newPartsCost} onChange={(e) => setNewPartsCost(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Downtime (min)</label>
              <Input type="number" min={0} value={newDowntime} onChange={(e) => setNewDowntime(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Next Service Date</label>
              <Input type="date" value={newNextDate} onChange={(e) => setNewNextDate(e.target.value)} />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-semibold">Vendor (Optional)</label>
              <Select value={newVendorId} onChange={(e) => setNewVendorId(e.target.value)}>
                <option value="">Internal CMRL IT</option>
                {vendors.map((v) => (
                  <option key={v.id} value={v.id}>{v.name}</option>
                ))}
              </Select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Work Result</label>
              <Select value={newResult} onChange={(e) => setNewResult(e.target.value)}>
                <option value="COMPLETED">Completed</option>
                <option value="PARTIAL">Partial</option>
                <option value="PENDING">Pending</option>
                <option value="FAILED">Failed</option>
                <option value="DEFERRED">Deferred</option>
              </Select>
            </div>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Service Attachment (Optional)</label>
            <input type="file" accept=".pdf,.png,.jpg,.jpeg,.txt" onChange={(e) => setNewFile(e.target.files?.[0] || null)} className="text-xs" />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setCreateOpen(false)}>Cancel</Button>
            <Button type="submit">Save Service Event</Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
