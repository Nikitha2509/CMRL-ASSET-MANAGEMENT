import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Plus,
  Search,
  Wrench,
} from "lucide-react";
import { api, getApiErrorMessage, resolveBackendUrl } from "@/api/client";
import { PriorityBadge, TicketStatusBadge } from "@/components/StatusBadge";
import { Button, Card, Input, Modal, PageHeader, Select, Textarea } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { formatCurrencyINR, formatDateTime } from "@/lib/utils";
import type { Asset, MaintenanceTicket, SparePart } from "@/types";

interface TicketSummary {
  open_tickets: number;
  pending_tickets: number;
  resolved_tickets: number;
  overdue_tickets: number;
  avg_resolution_hours: number;
}

export function MaintenancePage() {
  const { hasRole } = useAuth();
  const [searchParams] = useSearchParams();
  const canReport = hasRole("ADMIN", "TECHNICIAN", "STORE_KEEPER");
  const canRepair = hasRole("ADMIN", "TECHNICIAN");

  const [tickets, setTickets] = useState<MaintenanceTicket[]>([]);
  const [summary, setSummary] = useState<TicketSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [priorityFilter, setPriorityFilter] = useState("");
  const [assignedToMe, setAssignedToMe] = useState(false);

  const [assets, setAssets] = useState<Asset[]>([]);
  const [techs, setTechs] = useState<{ id: number; full_name: string; employee_id: string }[]>([]);

  // Report Fault Modal
  const [createOpen, setCreateOpen] = useState(!!searchParams.get("asset"));
  const [assetCode, setAssetCode] = useState(searchParams.get("asset") || "");
  const [faultCat, setFaultCat] = useState("Hardware Failure");
  const [priority, setPriority] = useState("HIGH");
  const [description, setDescription] = useState("");
  const [assignedTechId, setAssignedTechId] = useState("");
  const [photoFile, setPhotoFile] = useState<File | null>(null);
  const [createErr, setCreateErr] = useState("");

  // Ticket Repair Workspace Modal
  const [activeTicket, setActiveTicket] = useState<MaintenanceTicket | null>(null);
  const [updStatus, setUpdStatus] = useState("IN_PROGRESS");
  const [updTechId, setUpdTechId] = useState("");
  const [repairNotes, setRepairNotes] = useState("");
  const [spareParts, setSpareParts] = useState("");
  const [laborCost, setLaborCost] = useState("0");
  const [downtimeMins, setDowntimeMins] = useState("");
  const [nextServiceDate, setNextServiceDate] = useState("");
  const [targetAssetStatus, setTargetAssetStatus] = useState("");
  const [compatibleParts, setCompatibleParts] = useState<SparePart[]>([]);
  const [selectedParts, setSelectedParts] = useState<{ spare_part_id: number; quantity: number }[]>([]);
  const [ticketReservations, setTicketReservations] = useState<{ id: number; sku: string; part_name: string; quantity_reserved: number; quantity_issued: number; status: string }[]>([]);
  const [updErr, setUpdErr] = useState("");
  const [updNotice, setUpdNotice] = useState("");

  const fetchTickets = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.get<{ items: MaintenanceTicket[]; summary: TicketSummary }>("/tickets", {
        params: {
          search: search || undefined,
          status: statusFilter || undefined,
          priority: priorityFilter || undefined,
          assigned_to_me: assignedToMe || undefined,
        },
      });
      setTickets(res.data.items);
      setSummary(res.data.summary);
    } finally {
      setLoading(false);
    }
  }, [search, statusFilter, priorityFilter, assignedToMe]);

  useEffect(() => {
    fetchTickets();
  }, [fetchTickets]);

  useEffect(() => {
    Promise.all([
      api.get<{ items: Asset[] }>("/assets", { params: { page_size: 150 } }),
      api.get<{ id: number; full_name: string; employee_id: string }[]>("/tickets/technicians"),
    ]).then(([aRes, tRes]) => {
      setAssets(aRes.data.items.filter((x) => x.status !== "RETIRED"));
      setTechs(tRes.data);
    });
  }, []);

  const handleCreateTicket = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreateErr("");
    try {
      const res = await api.post<MaintenanceTicket>("/tickets", {
        asset_code_or_id: assetCode,
        fault_category: faultCat,
        priority,
        description,
        assigned_to: assignedTechId ? Number(assignedTechId) : null,
      });
      if (photoFile) {
        const fd = new FormData();
        fd.append("file", photoFile);
        await api.post(`/tickets/${res.data.ticket_number}/photo`, fd);
      }
      setCreateOpen(false);
      setDescription("");
      setPhotoFile(null);
      fetchTickets();
    } catch (err) {
      setCreateErr(getApiErrorMessage(err, "Failed to report fault"));
    }
  };

  const loadTicketWorkspaceExtras = useCallback(async (t: MaintenanceTicket) => {
    setUpdErr("");
    setUpdNotice("");
    setSelectedParts([]);
    try {
      const [compRes, resvRes] = await Promise.all([
        api.get<SparePart[]>(`/spare-parts/compatible/${t.asset_id}`),
        api.get(`/tickets/${t.ticket_number}/reservations`),
      ]);
      setCompatibleParts(compRes.data);
      setTicketReservations(resvRes.data);
    } catch {
      setCompatibleParts([]);
      setTicketReservations([]);
    }
  }, []);

  const handleAcceptTicket = async (tnum: string) => {
    const res = await api.post<MaintenanceTicket>(`/tickets/${tnum}/accept`);
    setActiveTicket(res.data);
    loadTicketWorkspaceExtras(res.data);
    fetchTickets();
  };

  const handleUpdateTicket = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeTicket) return;
    setUpdErr("");
    setUpdNotice("");
    try {
      const res = await api.post<MaintenanceTicket>(`/tickets/${activeTicket.ticket_number}/update`, {
        status: updStatus,
        assigned_to: updTechId ? Number(updTechId) : null,
        repair_notes: repairNotes,
        spare_parts_used: spareParts || null,
        parts_used: selectedParts.length > 0 ? selectedParts : undefined,
        labor_cost: Number(laborCost || 0),
        downtime_minutes: downtimeMins ? Number(downtimeMins) : undefined,
        next_service_date: nextServiceDate || null,
        asset_target_status: targetAssetStatus || null,
      });
      setActiveTicket(res.data);
      setRepairNotes("");
      setSpareParts("");
      setLaborCost("0");
      setDowntimeMins("");
      setNextServiceDate("");
      setSelectedParts([]);
      setUpdNotice("Repair update saved and Service History + Spare Stock updated automatically.");
      await loadTicketWorkspaceExtras(res.data);
      fetchTickets();
    } catch (err) {
      setUpdErr(getApiErrorMessage(err, "Failed to update repair ticket"));
    }
  };

  const handleReserveSelectedParts = async () => {
    if (!activeTicket || selectedParts.length === 0) return;
    setUpdErr("");
    try {
      await api.post(`/tickets/${activeTicket.ticket_number}/reserve-parts`, selectedParts);
      setSelectedParts([]);
      setUpdNotice("Selected spare parts reserved for this repair ticket.");
      await loadTicketWorkspaceExtras(activeTicket);
    } catch (err) {
      setUpdErr(getApiErrorMessage(err, "Failed to reserve parts"));
    }
  };

  const handleReleaseReservedParts = async () => {
    if (!activeTicket) return;
    setUpdErr("");
    try {
      await api.post(`/tickets/${activeTicket.ticket_number}/return-parts`);
      setUpdNotice("Released unused reserved parts back to available stock.");
      await loadTicketWorkspaceExtras(activeTicket);
    } catch (err) {
      setUpdErr(getApiErrorMessage(err, "Failed to release reservations"));
    }
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Fault & Maintenance Management"
        subtitle="End-to-end fault ticketing (CMRL-TKT), SLA monitoring, technician assignments & repair workflows"
        actions={
          canReport && (
            <Button variant="danger" size="sm" onClick={() => setCreateOpen(true)}>
              <Plus className="h-4 w-4" /> Report Asset Fault
            </Button>
          )
        }
      />

      {/* Maintenance KPIs */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">Open Tickets</p>
          <p className="mt-1 text-2xl font-bold text-red-600">{summary?.open_tickets ?? "—"}</p>
        </Card>
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">In Progress / Pending</p>
          <p className="mt-1 text-2xl font-bold text-amber-600">{summary?.pending_tickets ?? "—"}</p>
        </Card>
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">Resolved / Closed</p>
          <p className="mt-1 text-2xl font-bold text-emerald-600">{summary?.resolved_tickets ?? "—"}</p>
        </Card>
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">Avg Resolution Time</p>
          <p className="mt-1 text-2xl font-bold text-[#0066B3]">{summary ? `${summary.avg_resolution_hours}h` : "—"}</p>
        </Card>
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">Overdue SLA</p>
          <p className="mt-1 text-2xl font-bold text-red-700">{summary?.overdue_tickets ?? "—"}</p>
        </Card>
      </div>

      {/* Filters */}
      <Card className="p-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
          <div className="relative sm:col-span-2">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search Ticket ID, Asset ID, fault category..."
              className="pl-9"
            />
          </div>
          <Select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
            <option value="">All Ticket Statuses</option>
            <option value="OPEN">Open</option>
            <option value="ASSIGNED">Assigned</option>
            <option value="IN_PROGRESS">In Progress</option>
            <option value="WAITING_SPARE_PARTS">Waiting Spare Parts</option>
            <option value="RESOLVED">Resolved</option>
            <option value="CLOSED">Closed</option>
          </Select>
          <div className="flex items-center gap-2">
            <Select value={priorityFilter} onChange={(e) => setPriorityFilter(e.target.value)}>
              <option value="">All Priorities</option>
              <option value="CRITICAL">Critical</option>
              <option value="HIGH">High</option>
              <option value="MEDIUM">Medium</option>
              <option value="LOW">Low</option>
            </Select>
            <label className="flex shrink-0 items-center gap-1.5 text-xs font-medium">
              <input
                type="checkbox"
                checked={assignedToMe}
                onChange={(e) => setAssignedToMe(e.target.checked)}
              />
              Mine
            </label>
          </div>
        </div>
      </Card>

      {/* Tickets Table */}
      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold uppercase text-slate-500 dark:border-slate-800 dark:bg-slate-950">
              <tr>
                <th className="px-4 py-3">Ticket No</th>
                <th className="px-4 py-3">Asset</th>
                <th className="px-4 py-3">Location</th>
                <th className="px-4 py-3">Fault Category</th>
                <th className="px-4 py-3">Priority</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Technician</th>
                <th className="px-4 py-3">Reported</th>
                <th className="px-4 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-xs dark:divide-slate-800">
              {loading ? (
                <tr>
                  <td colSpan={9} className="px-4 py-10 text-center text-slate-500">
                    Loading maintenance tickets...
                  </td>
                </tr>
              ) : tickets.length === 0 ? (
                <tr>
                  <td colSpan={9} className="px-4 py-10 text-center text-slate-500">
                    No maintenance tickets match filters.
                  </td>
                </tr>
              ) : (
                tickets.map((t) => (
                  <tr key={t.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                    <td className="px-4 py-3 font-mono font-bold text-slate-900 dark:text-slate-100">
                      {t.ticket_number}
                      {t.is_overdue && (
                        <span className="ml-1.5 inline-flex items-center gap-0.5 rounded bg-red-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
                          <Clock className="h-2.5 w-2.5" /> OVERDUE
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <Link
                        to={`/assets/${t.asset_id}`}
                        className="font-mono font-bold text-[#0066B3] hover:underline dark:text-sky-400"
                      >
                        {t.asset_id}
                      </Link>
                      <span className="block text-slate-500">{t.asset_name}</span>
                    </td>
                    <td className="px-4 py-3">{t.location_name}</td>
                    <td className="px-4 py-3 font-medium">{t.fault_category}</td>
                    <td className="px-4 py-3">
                      <PriorityBadge priority={t.priority} />
                    </td>
                    <td className="px-4 py-3">
                      <TicketStatusBadge status={t.status} />
                    </td>
                    <td className="px-4 py-3">{t.assigned_to_name || "Unassigned"}</td>
                    <td className="px-4 py-3 text-slate-500">{formatDateTime(t.reported_at)}</td>
                    <td className="px-4 py-3 text-right">
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => {
                          setActiveTicket(t);
                          setUpdStatus(t.status === "OPEN" ? "IN_PROGRESS" : t.status);
                          setUpdTechId(t.assigned_to ? String(t.assigned_to) : "");
                          setTargetAssetStatus("");
                          loadTicketWorkspaceExtras(t);
                        }}
                      >
                        <Wrench className="h-3.5 w-3.5" /> Inspect
                      </Button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </Card>

      {/* Report Fault Modal */}
      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Report IT Asset Fault">
        <form onSubmit={handleCreateTicket} className="space-y-4">
          {createErr && <div className="rounded bg-red-50 p-2.5 text-xs text-red-700">{createErr}</div>}
          <div>
            <label className="mb-1 block text-xs font-semibold">Select Affected Asset *</label>
            <Select required value={assetCode} onChange={(e) => setAssetCode(e.target.value)}>
              <option value="">Choose asset...</option>
              {assets.map((a) => (
                <option key={a.id} value={a.asset_id}>
                  {a.asset_id} — {a.name} ({a.location.name})
                </option>
              ))}
            </Select>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-semibold">Fault Category *</label>
              <Select value={faultCat} onChange={(e) => setFaultCat(e.target.value)}>
                <option value="Hardware Failure">Hardware Failure</option>
                <option value="Network Connectivity">Network Connectivity</option>
                <option value="Power / Battery">Power / Battery</option>
                <option value="Camera Offline">Camera Offline</option>
                <option value="Peripheral Fault">Peripheral Fault</option>
                <option value="Storage Array">Storage Array</option>
                <option value="OS / Software">OS / Software</option>
              </Select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Priority *</label>
              <Select value={priority} onChange={(e) => setPriority(e.target.value)}>
                <option value="LOW">LOW</option>
                <option value="MEDIUM">MEDIUM</option>
                <option value="HIGH">HIGH</option>
                <option value="CRITICAL">CRITICAL</option>
              </Select>
            </div>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Assign Technician (Optional)</label>
            <Select value={assignedTechId} onChange={(e) => setAssignedTechId(e.target.value)}>
              <option value="">Leave in Open Queue</option>
              {techs.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.full_name} ({t.employee_id})
                </option>
              ))}
            </Select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Fault Description *</label>
            <Textarea
              required
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Describe hardware error, indicator lights, or impact..."
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Supporting Photograph (Optional)</label>
            <input
              type="file"
              accept=".png,.jpg,.jpeg,.webp"
              onChange={(e) => setPhotoFile(e.target.files?.[0] || null)}
              className="block w-full text-xs text-slate-500"
            />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="danger">
              Create Ticket &amp; Flag Asset
            </Button>
          </div>
        </form>
      </Modal>

      {/* Ticket Detail & Technician Repair Modal */}
      <Modal
        open={!!activeTicket}
        onClose={() => setActiveTicket(null)}
        title={activeTicket ? `${activeTicket.ticket_number} — ${activeTicket.asset_id}` : ""}
        subtitle={activeTicket ? `${activeTicket.location_name} • ${activeTicket.fault_category}` : ""}
        maxWidth="max-w-2xl"
      >
        {activeTicket && (
          <div className="space-y-4">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs dark:border-slate-800 dark:bg-slate-950">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <PriorityBadge priority={activeTicket.priority} />
                  <TicketStatusBadge status={activeTicket.status} />
                  {activeTicket.is_overdue && (
                    <span className="inline-flex items-center gap-1 font-semibold text-red-600">
                      <AlertTriangle className="h-3.5 w-3.5" /> Overdue SLA
                    </span>
                  )}
                </div>
                {canRepair && activeTicket.status in { OPEN: 1, ASSIGNED: 1 } && (
                  <Button size="sm" variant="secondary" onClick={() => handleAcceptTicket(activeTicket.ticket_number)}>
                    <CheckCircle2 className="h-3.5 w-3.5" /> Accept &amp; Start Repair
                  </Button>
                )}
              </div>
              <p className="mt-2 text-sm text-slate-800 dark:text-slate-200">{activeTicket.description}</p>
              {activeTicket.supporting_photo_url && (
                <a
                  href={resolveBackendUrl(activeTicket.supporting_photo_url)}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-2 inline-block text-xs font-medium text-[#0066B3] hover:underline"
                >
                  View Supporting Fault Photo
                </a>
              )}
            </div>

            {/* Repair Logs Timeline */}
            <div>
              <h4 className="mb-2 text-xs font-bold uppercase tracking-wider text-slate-500">Maintenance Log</h4>
              <div className="max-h-48 space-y-2 overflow-y-auto">
                {activeTicket.updates.map((u) => (
                  <div key={u.id} className="rounded border border-slate-200 p-2.5 text-xs dark:border-slate-800">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-slate-800 dark:text-slate-200">
                        {u.updated_by_name} → {u.new_status.replace(/_/g, " ")}
                      </span>
                      <span className="text-[10px] text-slate-400">{formatDateTime(u.created_at)}</span>
                    </div>
                    <p className="mt-1 text-slate-600 dark:text-slate-300">{u.repair_notes}</p>
                    {u.spare_parts_used && (
                      <p className="mt-1 font-mono text-[11px] text-[#0066B3]">Spare Parts: {u.spare_parts_used}</p>
                    )}
                  </div>
                ))}
              </div>
            </div>

            {canRepair && activeTicket.status !== "CLOSED" && (
              <form onSubmit={handleUpdateTicket} className="space-y-3 border-t border-slate-200 pt-4 dark:border-slate-800">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                    Technician Repair Workspace (Auto-links Service History &amp; Spare Stock)
                  </h4>
                  <Link to={`/assets/${activeTicket.asset_id}`} className="text-xs font-medium text-[#0066B3] hover:underline">
                    Open Asset Service History &rarr;
                  </Link>
                </div>
                {updErr && <div className="rounded bg-red-50 p-2 text-xs text-red-700">{updErr}</div>}
                {updNotice && <div className="rounded bg-emerald-50 p-2 text-xs text-emerald-700">{updNotice}</div>}

                {ticketReservations.length > 0 && (
                  <div className="rounded-lg border border-sky-200 bg-sky-50/50 p-2.5 text-xs dark:border-sky-900 dark:bg-sky-950/20">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-[#0066B3] dark:text-sky-300">Reserved Spare Parts for Ticket</span>
                      <button type="button" onClick={handleReleaseReservedParts} className="text-[11px] font-semibold text-amber-700 hover:underline">
                        Release / Return Unused
                      </button>
                    </div>
                    <div className="mt-1 space-y-1">
                      {ticketReservations.map((r) => (
                        <div key={r.id} className="flex justify-between text-[11px]">
                          <span>{r.sku} — {r.part_name}</span>
                          <span className="font-mono">Reserved: {r.quantity_reserved} | Issued: {r.quantity_issued} ({r.status})</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <div>
                    <label className="mb-1 block text-xs font-semibold">Ticket Status</label>
                    <Select value={updStatus} onChange={(e) => setUpdStatus(e.target.value)}>
                      <option value="ASSIGNED">Assigned</option>
                      <option value="IN_PROGRESS">In Progress</option>
                      <option value="WAITING_SPARE_PARTS">Waiting Spare Parts</option>
                      <option value="RESOLVED">Resolved</option>
                      <option value="CLOSED">Closed</option>
                    </Select>
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold">Assigned Technician</label>
                    <Select value={updTechId} onChange={(e) => setUpdTechId(e.target.value)}>
                      <option value="">Keep current</option>
                      {techs.map((t) => (
                        <option key={t.id} value={t.id}>
                          {t.full_name}
                        </option>
                      ))}
                    </Select>
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold">Resulting Asset Status</label>
                    <Select value={targetAssetStatus} onChange={(e) => setTargetAssetStatus(e.target.value)}>
                      <option value="">Auto-sync from ticket</option>
                      <option value="UNDER_REPAIR">Under Repair</option>
                      <option value="WORKING">Working (Repaired)</option>
                      <option value="IN_STORE">In Store (Spare)</option>
                      <option value="RETIRED">Retired (Beyond Repair)</option>
                    </Select>
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <div>
                    <label className="mb-1 block text-xs font-semibold">Labor Cost (INR)</label>
                    <Input type="number" min={0} step="0.01" value={laborCost} onChange={(e) => setLaborCost(e.target.value)} />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold">Downtime (Minutes)</label>
                    <Input type="number" min={0} value={downtimeMins} onChange={(e) => setDowntimeMins(e.target.value)} placeholder="Auto on resolve" />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold">Next Service Date</label>
                    <Input type="date" value={nextServiceDate} onChange={(e) => setNextServiceDate(e.target.value)} />
                  </div>
                </div>

                <div>
                  <label className="mb-1 block text-xs font-semibold">Repair Notes *</label>
                  <Textarea
                    required
                    rows={2}
                    value={repairNotes}
                    onChange={(e) => setRepairNotes(e.target.value)}
                    placeholder="Diagnostics, replacement actions, verification test..."
                  />
                </div>

                {/* Compatible Spare Parts Picker */}
                <div className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
                  <div className="mb-2 flex items-center justify-between">
                    <span className="text-xs font-semibold">Select Spare Parts Used / Reserve from Store</span>
                    <Link to="/spare-parts" className="text-[11px] font-medium text-[#0066B3] hover:underline">
                      Browse Full Catalog
                    </Link>
                  </div>
                  {compatibleParts.length === 0 ? (
                    <p className="text-[11px] text-slate-400">No compatible spare parts catalogued yet.</p>
                  ) : (
                    <div className="max-h-32 space-y-1.5 overflow-y-auto">
                      {compatibleParts.map((sp) => {
                        const sel = selectedParts.find((x) => x.spare_part_id === sp.id);
                        return (
                          <div key={sp.id} className="flex items-center justify-between gap-2 rounded border border-slate-100 px-2 py-1 text-xs dark:border-slate-800">
                            <div className="min-w-0 flex-1">
                              <span className="font-mono font-semibold text-[#0066B3]">{sp.sku}</span>{" "}
                              <span className="font-medium">{sp.name}</span>
                              <span className="ml-2 text-[11px] text-slate-400">
                                Avail: {sp.available_quantity} {sp.unit_of_measure} • {formatCurrencyINR(sp.unit_cost)}
                              </span>
                            </div>
                            <Input
                              type="number"
                              min={0}
                              max={sp.available_quantity}
                              value={sel ? sel.quantity : 0}
                              onChange={(e) => {
                                const q = Math.max(0, Number(e.target.value || 0));
                                setSelectedParts((prev) => {
                                  const rest = prev.filter((x) => x.spare_part_id !== sp.id);
                                  return q > 0 ? [...rest, { spare_part_id: sp.id, quantity: q }] : rest;
                                });
                              }}
                              className="h-7 w-16 text-xs"
                            />
                          </div>
                        );
                      })}
                    </div>
                  )}
                  {selectedParts.length > 0 && (
                    <div className="mt-2 flex items-center justify-between text-[11px]">
                      <span className="font-semibold text-emerald-700 dark:text-emerald-300">
                        Parts Cost:{" "}
                        {formatCurrencyINR(
                          selectedParts.reduce((sum, item) => {
                            const sp = compatibleParts.find((p) => p.id === item.spare_part_id);
                            return sum + (sp ? Number(sp.unit_cost) * item.quantity : 0);
                          }, 0)
                        )}
                      </span>
                      <Button type="button" size="sm" variant="outline" onClick={handleReserveSelectedParts}>
                        Reserve Only (Hold for Ticket)
                      </Button>
                    </div>
                  )}
                </div>

                <div>
                  <label className="mb-1 block text-xs font-semibold">Additional Parts Note (Optional)</label>
                  <Input
                    value={spareParts}
                    onChange={(e) => setSpareParts(e.target.value)}
                    placeholder="Auto-filled from selected spares or enter manual note..."
                  />
                </div>
                <div className="flex justify-end gap-2">
                  <Button type="button" variant="outline" onClick={() => setActiveTicket(null)}>
                    Close
                  </Button>
                  <Button type="submit">Save Repair Update</Button>
                </div>
              </form>
            )}
          </div>
        )}
      </Modal>
    </div>
  );
}
