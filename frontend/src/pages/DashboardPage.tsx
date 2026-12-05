import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  Archive,
  ArrowRight,
  Box,
  CheckCircle2,
  Clock,
  MapPin,
  Package,
  Plus,
  QrCode,
  RefreshCcwDot,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Wrench,
} from "lucide-react";
import { api, getApiErrorMessage } from "@/api/client";
import { StationSidePanel } from "@/components/StationSidePanel";
import { Button, Card, PageHeader } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { useLive } from "@/context/LiveContext";
import { cn } from "@/lib/utils";
import type { DashboardResponse, StationDetailPanel, StationNodeSummary } from "@/types";

function getLocationStatusDot(node: StationNodeSummary): string {
  if (node.total_assets === 0) return "bg-slate-300 dark:bg-slate-600";
  if (node.not_working_count > 0 || node.health_status === "RED") return "bg-red-500";
  if (node.under_repair_count > 0 || node.health_status === "AMBER") return "bg-amber-500";
  return "bg-emerald-500";
}

export function DashboardPage() {
  const { lastEventTick } = useLive();
  const { hasRole } = useAuth();
  const canAdd = hasRole("ADMIN", "STORE_KEEPER");

  const [data, setData] = useState<DashboardResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [showEmptyLocations, setShowEmptyLocations] = useState(false);

  // Side panel state
  const [selectedLocId, setSelectedLocId] = useState<number | null>(null);
  const [stationDetail, setStationDetail] = useState<StationDetailPanel | null>(null);
  const [stationLoading, setStationLoading] = useState(false);

  const fetchDashboard = useCallback(async () => {
    setLoadError("");
    try {
      const res = await api.get<DashboardResponse>("/dashboard/monitor");
      setData(res.data);
    } catch (err) {
      setLoadError(getApiErrorMessage(err, "Unable to load dashboard telemetry."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchDashboard();
  }, [fetchDashboard, lastEventTick]);

  const handleSelectZone = async (locId: number) => {
    setSelectedLocId(locId);
    setStationLoading(true);
    try {
      const res = await api.get<StationDetailPanel>(`/dashboard/stations/${locId}`);
      setStationDetail(res.data);
    } finally {
      setStationLoading(false);
    }
  };

  const c = data?.counters;
  const allNodes = data?.nodes || [];
  const activeNodes = allNodes.filter((n) => n.total_assets > 0);
  const displayedNodes = showEmptyLocations ? allNodes : activeNodes;
  const hiddenEmptyCount = allNodes.length - activeNodes.length;

  const issuesCount = (c?.not_working ?? 0) + (c?.under_repair ?? 0);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Overview"
        subtitle="Quick summary of CMRL laptops, locations, store stock, and repairs"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Link to="/scanner">
              <Button variant="outline" size="sm">
                <QrCode className="h-4 w-4" />
                Scan QR
              </Button>
            </Link>
            <Link to="/assets">
              <Button variant="outline" size="sm">
                <Box className="h-4 w-4" />
                View All Assets
              </Button>
            </Link>
            {canAdd && (
              <Link to="/assets/new">
                <Button size="sm">
                  <Plus className="h-4 w-4" />
                  Add Asset
                </Button>
              </Link>
            )}
            <Button variant="ghost" size="sm" onClick={() => fetchDashboard()} title="Refresh" aria-label="Refresh dashboard">
              <RefreshCw className="h-4 w-4" />
            </Button>
          </div>
        }
      />

      {loadError && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300"
        >
          <span>{loadError}</span>
          <Button variant="outline" size="sm" onClick={() => fetchDashboard()}>
            Retry
          </Button>
        </div>
      )}

      {/* 4 Clear Clickable Summary Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Link to="/assets" className="block">
          <Card className="h-full p-5 transition-colors hover:border-[#0066B3]">
            <div className="flex items-center justify-between text-xs font-semibold text-slate-500 dark:text-slate-400">
              <span>Total Assets</span>
              <Box className="h-4 w-4 text-[#0066B3]" />
            </div>
            <p className="mt-2 text-3xl font-bold text-slate-900 dark:text-slate-100">{c?.total_assets ?? "—"}</p>
            <p className="mt-1 text-xs text-slate-500">All registered devices</p>
          </Card>
        </Link>

        <Link to="/assets?status=WORKING" className="block">
          <Card className="h-full border-l-4 border-l-emerald-500 p-5 transition-colors hover:border-[#0066B3]">
            <div className="flex items-center justify-between text-xs font-semibold text-emerald-700 dark:text-emerald-400">
              <span>In Use (Working)</span>
              <CheckCircle2 className="h-4 w-4" />
            </div>
            <p className="mt-2 text-3xl font-bold text-emerald-700 dark:text-emerald-300">{c?.working ?? "—"}</p>
            <p className="mt-1 text-xs text-slate-500">Assigned to staff</p>
          </Card>
        </Link>

        <Link to="/assets?status=IN_STORE" className="block">
          <Card className="h-full border-l-4 border-l-blue-500 p-5 transition-colors hover:border-[#0066B3]">
            <div className="flex items-center justify-between text-xs font-semibold text-blue-700 dark:text-blue-400">
              <span>In Store</span>
              <Package className="h-4 w-4" />
            </div>
            <p className="mt-2 text-3xl font-bold text-blue-700 dark:text-blue-300">{c?.in_store ?? "—"}</p>
            <p className="mt-1 text-xs text-slate-500">Available spare stock</p>
          </Card>
        </Link>

        <Link to={issuesCount > 0 ? "/maintenance" : "/assets?status=RETIRED"} className="block">
          <Card className="h-full border-l-4 border-l-amber-500 p-5 transition-colors hover:border-[#0066B3]">
            <div className="flex items-center justify-between text-xs font-semibold text-slate-600 dark:text-slate-400">
              <span>Repairs &amp; Scrap</span>
              {issuesCount > 0 ? (
                <AlertTriangle className="h-4 w-4 text-amber-500" />
              ) : (
                <Archive className="h-4 w-4 text-slate-500" />
              )}
            </div>
            <div className="mt-2 flex items-baseline gap-3">
              <p className="text-3xl font-bold text-slate-900 dark:text-slate-100">{c?.retired ?? "—"}</p>
              <span className="text-xs font-medium text-slate-500">
                retired{issuesCount > 0 ? ` • ${issuesCount} in repair` : ""}
              </span>
            </div>
            <p className="mt-1 text-xs text-slate-500">
              {issuesCount > 0 ? "View open repairs" : "Scrap room / decommissioned"}
            </p>
          </Card>
        </Link>
      </div>

      {/* Attention Strip */}
      {c && (c.open_tickets > 0 || c.expiring_warranty_30d > 0 || c.low_stock_categories > 0) && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Link
            to="/maintenance"
            className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm transition-colors hover:border-[#0066B3] dark:border-slate-800 dark:bg-slate-900"
          >
            <span className="flex items-center gap-2 font-medium text-slate-700 dark:text-slate-300">
              <Wrench className="h-4 w-4 text-amber-600" /> Open Repairs
            </span>
            <span className="font-semibold text-slate-900 dark:text-slate-100">
              {c.open_tickets}
              {c.overdue_tickets > 0 && (
                <span className="ml-1 text-xs text-red-600">({c.overdue_tickets} overdue)</span>
              )}
            </span>
          </Link>

          <Link
            to="/reports"
            className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm transition-colors hover:border-[#0066B3] dark:border-slate-800 dark:bg-slate-900"
          >
            <span className="flex items-center gap-2 font-medium text-slate-700 dark:text-slate-300">
              <ShieldAlert className="h-4 w-4 text-red-500" /> Warranty Expiring Soon
            </span>
            <span className="font-semibold text-slate-900 dark:text-slate-100">{c.expiring_warranty_30d}</span>
          </Link>

          <Link
            to="/inventory"
            className="flex items-center justify-between rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm transition-colors hover:border-[#0066B3] dark:border-slate-800 dark:bg-slate-900"
          >
            <span className="flex items-center gap-2 font-medium text-slate-700 dark:text-slate-300">
              <Package className="h-4 w-4 text-[#0066B3]" /> Low Stock Alerts
            </span>
            <span className="font-semibold text-slate-900 dark:text-slate-100">{c.low_stock_categories}</span>
          </Link>
        </div>
      )}

      {/* Main Content: Locations (Left) + Recent Activity (Right) */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Locations Grid */}
        <Card className="p-5 lg:col-span-2">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">Assets by Location</h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Click any floor or room to view the laptops there.
              </p>
            </div>
            {hiddenEmptyCount > 0 && (
              <button
                onClick={() => setShowEmptyLocations((v) => !v)}
                className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
              >
                {showEmptyLocations ? "Hide empty locations" : `Show empty (${hiddenEmptyCount})`}
              </button>
            )}
          </div>

          {loading && !data ? (
            <div className="py-12 text-center text-sm text-slate-500">Loading locations...</div>
          ) : displayedNodes.length === 0 ? (
            <div className="py-12 text-center text-sm text-slate-500">No assets assigned to locations yet.</div>
          ) : (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {displayedNodes.map((n) => (
                <button
                  key={n.location_id}
                  onClick={() => handleSelectZone(n.location_id)}
                  className={cn(
                    "flex items-center justify-between rounded-xl border p-4 text-left transition-all hover:border-[#0066B3] hover:shadow-xs",
                    selectedLocId === n.location_id
                      ? "border-[#0066B3] bg-sky-50/60 dark:bg-sky-950/25"
                      : "border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-950/60"
                  )}
                >
                  <div className="min-w-0 pr-3">
                    <div className="flex items-center gap-2">
                      <span className={cn("h-2.5 w-2.5 shrink-0 rounded-full", getLocationStatusDot(n))} />
                      <span className="truncate text-sm font-semibold text-slate-900 dark:text-slate-100">
                        {n.name}
                      </span>
                    </div>
                    <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                      {n.working_count > 0 && (
                        <span className="text-emerald-700 dark:text-emerald-400">{n.working_count} working</span>
                      )}
                      {n.in_store_count > 0 && (
                        <span className="text-blue-700 dark:text-blue-400">{n.in_store_count} in store</span>
                      )}
                      {n.not_working_count + n.under_repair_count > 0 && (
                        <span className="text-amber-700 dark:text-amber-400">
                          {n.not_working_count + n.under_repair_count} repair
                        </span>
                      )}
                      {n.retired_count > 0 && <span className="text-slate-500">{n.retired_count} retired</span>}
                      {n.total_assets === 0 && <span>No assets</span>}
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <span className="rounded-lg bg-slate-100 px-2.5 py-1 text-sm font-bold text-slate-800 dark:bg-slate-800 dark:text-slate-200">
                      {n.total_assets}
                    </span>
                    <ArrowRight className="h-4 w-4 text-slate-400" />
                  </div>
                </button>
              ))}
            </div>
          )}
        </Card>

        {/* Recent Activity */}
        <Card className="p-5">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-base font-bold text-slate-900 dark:text-slate-100">Recent Activity</h2>
            <Clock className="h-4 w-4 text-slate-400" />
          </div>

          {!data || data.ticker.length === 0 ? (
            <p className="py-8 text-center text-xs text-slate-500">No recent updates yet.</p>
          ) : (
            <div className="divide-y divide-slate-100 dark:divide-slate-800">
              {data.ticker.slice(0, 6).map((item) => (
                <Link
                  key={item.id}
                  to={
                    item.asset_id.startsWith("CMRL-IT-") || item.asset_id.startsWith("CMRL-LAPTOP-")
                      ? `/assets/${item.asset_id}`
                      : "/maintenance"
                  }
                  className="block py-3 transition-colors first:pt-0 last:pb-0 hover:bg-slate-50/60 dark:hover:bg-slate-800/30"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs font-bold text-[#0066B3] dark:text-sky-400">
                      {item.asset_id}
                    </span>
                    <span className="text-[11px] text-slate-400">{item.time_display}</span>
                  </div>
                  <p className="mt-0.5 text-xs font-medium text-slate-800 dark:text-slate-200">{item.event_label}</p>
                  <p className="mt-0.5 flex items-center gap-1 text-[11px] text-slate-500">
                    <MapPin className="h-3 w-3" /> {item.location_name}
                  </p>
                </Link>
              ))}
            </div>
          )}
        </Card>
      </div>

      {/* Warranty, Service & Replacement Executive Strip */}
      {c && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Link
            to="/assets"
            className="flex items-center justify-between rounded-xl border border-emerald-200/80 bg-emerald-50/40 px-4 py-3 text-xs transition-colors hover:border-emerald-400 dark:border-emerald-900/60 dark:bg-emerald-950/20"
          >
            <span className="flex items-center gap-2 font-medium text-emerald-800 dark:text-emerald-300">
              <ShieldCheck className="h-4 w-4" /> Warranty Overview
            </span>
            <span className="font-mono font-bold text-emerald-700 dark:text-emerald-300">
              {c.active_warranty_count ?? 0} active • {c.expiring_warranty_count ?? c.expiring_warranty_30d} exp • {c.expired_warranty_count ?? 0} expired
            </span>
          </Link>
          <Link
            to="/service-history"
            className="flex items-center justify-between rounded-xl border border-amber-200/80 bg-amber-50/40 px-4 py-3 text-xs transition-colors hover:border-amber-400 dark:border-amber-900/60 dark:bg-amber-950/20"
          >
            <span className="flex items-center gap-2 font-medium text-amber-800 dark:text-amber-300">
              <Wrench className="h-4 w-4" /> Overdue Inspections / Service
            </span>
            <span className="font-mono font-bold text-amber-700 dark:text-amber-300">
              {c.overdue_service_count ?? 0} overdue
            </span>
          </Link>
          <Link
            to="/replacement"
            className="flex items-center justify-between rounded-xl border border-rose-200/80 bg-rose-50/40 px-4 py-3 text-xs transition-colors hover:border-rose-400 dark:border-rose-900/60 dark:bg-rose-950/20"
          >
            <span className="flex items-center gap-2 font-medium text-rose-800 dark:text-rose-300">
              <RefreshCcwDot className="h-4 w-4" /> Replacement Candidates
            </span>
            <span className="font-mono font-bold text-rose-700 dark:text-rose-300">
              {c.high_priority_replacements ?? 0} high priority
            </span>
          </Link>
        </div>
      )}

      {/* Click-to-inspect Location Slide-Over Side Panel */}
      <StationSidePanel
        detail={stationDetail}
        loading={stationLoading}
        onClose={() => {
          setSelectedLocId(null);
          setStationDetail(null);
        }}
      />
    </div>
  );
}
