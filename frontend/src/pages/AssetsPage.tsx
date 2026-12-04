import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  ArrowUpDown,
  ChevronLeft,
  ChevronRight,
  Download,
  Eye,
  Plus,
  QrCode,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { api, downloadAuthorizedFile, getApiErrorMessage } from "@/api/client";
import { QRLabelModal } from "@/components/QRLabelModal";
import { AssetStatusBadge, LifecycleStageBadge, WarrantyBadge } from "@/components/StatusBadge";
import { Button, Card, Input, Modal, PageHeader, Select } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { cn, formatDate } from "@/lib/utils";
import type { Asset, AssetListResponse, Category, Location } from "@/types";

const STATUS_PILLS = [
  { value: "", label: "All" },
  { value: "WORKING", label: "Working" },
  { value: "IN_STORE", label: "In Store" },
  { value: "UNDER_REPAIR", label: "Under Repair" },
  { value: "NOT_WORKING", label: "Not Working" },
  { value: "RETIRED", label: "Retired" },
];

function formatQuickSpecs(desc?: string | null): string {
  if (!desc) return "—";
  const parts = desc
    .split("|")
    .map((p) => p.trim())
    .filter(Boolean);
  const map: Record<string, string> = {};
  for (const part of parts) {
    const idx = part.indexOf(":");
    if (idx !== -1) {
      map[part.slice(0, idx).trim().toLowerCase()] = part.slice(idx + 1).trim();
    }
  }
  const summary = [map["ram"], map["processor"], map["os"]].filter(Boolean);
  if (summary.length > 0) return summary.join(" • ");
  return desc.length > 40 ? `${desc.slice(0, 39)}…` : desc;
}

export function AssetsPage() {
  const { hasRole } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const canRegister = hasRole("ADMIN", "STORE_KEEPER");
  const canDelete = hasRole("ADMIN");

  const [data, setData] = useState<AssetListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState(searchParams.get("search") || "");
  const [categoryId, setCategoryId] = useState(searchParams.get("category_id") || "");
  const [locationId, setLocationId] = useState(searchParams.get("location_id") || "");
  const [statusFilter, setStatusFilter] = useState(searchParams.get("status") || "");
  const [warrantyFilter, setWarrantyFilter] = useState(searchParams.get("warranty_state") || "");
  const [lifecycleFilter, setLifecycleFilter] = useState(searchParams.get("lifecycle_stage") || "");
  const [sortBy, setSortBy] = useState("asset_id");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [page, setPage] = useState(1);
  const [qrAsset, setQrAsset] = useState<Asset | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Asset | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteErr, setDeleteErr] = useState("");
  const [notice, setNotice] = useState("");

  const [categories, setCategories] = useState<Category[]>([]);
  const [locations, setLocations] = useState<Location[]>([]);

  useEffect(() => {
    Promise.all([api.get<Category[]>("/master/categories"), api.get<Location[]>("/locations")]).then(
      ([cRes, lRes]) => {
        setCategories(cRes.data);
        setLocations(lRes.data);
      }
    );
  }, []);

  // Sync status from URL query changes (e.g. clicking Dashboard summary cards)
  useEffect(() => {
    const urlStatus = searchParams.get("status") || "";
    const urlLoc = searchParams.get("location_id") || "";
    setStatusFilter(urlStatus);
    setLocationId(urlLoc);
  }, [searchParams]);

  const fetchAssets = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.get<AssetListResponse>("/assets", {
        params: {
          search: search || undefined,
          category_id: categoryId || undefined,
          location_id: locationId || undefined,
          status: statusFilter || undefined,
          warranty_state: warrantyFilter || undefined,
          lifecycle_stage: lifecycleFilter || undefined,
          sort_by: sortBy,
          sort_dir: sortDir,
          page,
          page_size: 20,
        },
      });
      setData(res.data);
    } finally {
      setLoading(false);
    }
  }, [search, categoryId, locationId, statusFilter, warrantyFilter, lifecycleFilter, sortBy, sortDir, page]);

  useEffect(() => {
    fetchAssets();
  }, [fetchAssets]);

  const toggleSort = (col: string) => {
    if (sortBy === col) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortBy(col);
      setSortDir("asc");
    }
    setPage(1);
  };

  const applyStatusFilter = (status: string) => {
    setStatusFilter(status);
    setPage(1);
    const next = new URLSearchParams(searchParams);
    if (status) next.set("status", status);
    else next.delete("status");
    setSearchParams(next, { replace: true });
  };

  const clearAllFilters = () => {
    setSearch("");
    setCategoryId("");
    setLocationId("");
    setStatusFilter("");
    setWarrantyFilter("");
    setLifecycleFilter("");
    setPage(1);
    setSearchParams({}, { replace: true });
  };

  const handleExport = async (fmt: "csv" | "xlsx") => {
    const params = new URLSearchParams({ format: fmt });
    if (search) params.set("search", search);
    if (categoryId) params.set("category_id", categoryId);
    if (locationId) params.set("location_id", locationId);
    if (statusFilter) params.set("status", statusFilter);
    if (warrantyFilter) params.set("warranty_state", warrantyFilter);
    if (lifecycleFilter) params.set("lifecycle_stage", lifecycleFilter);
    await downloadAuthorizedFile(`/api/assets/export?${params.toString()}`, `cmrl_assets.${fmt}`);
  };

  const hasActiveFilters = Boolean(search || categoryId || locationId || statusFilter || warrantyFilter || lifecycleFilter);

  return (
    <div className="space-y-5">
      <PageHeader
        title="All Assets"
        subtitle="Browse, search, and export CMRL IT devices"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" size="sm" onClick={() => handleExport("csv")}>
              <Download className="h-3.5 w-3.5" /> CSV
            </Button>
            <Button variant="outline" size="sm" onClick={() => handleExport("xlsx")}>
              <Download className="h-3.5 w-3.5" /> Excel
            </Button>
            {canRegister && (
              <Link to="/assets/new">
                <Button size="sm">
                  <Plus className="h-4 w-4" /> Add Asset
                </Button>
              </Link>
            )}
          </div>
        }
      />

      {/* Search, Quick Status Pills & Filters */}
      <Card className="space-y-3 p-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
          <div className="relative lg:col-span-2">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <Input
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              placeholder="Search by Asset ID, model, serial no., or staff name..."
              className="pl-9 pr-8"
            />
            {search && (
              <button
                type="button"
                onClick={() => {
                  setSearch("");
                  setPage(1);
                }}
                aria-label="Clear search"
                className="absolute right-2.5 top-2.5 text-slate-400 hover:text-slate-600"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>

          <Select
            value={locationId}
            onChange={(e) => {
              setLocationId(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All Locations</option>
            {locations.map((l) => (
              <option key={l.id} value={l.id}>
                {l.name}
              </option>
            ))}
          </Select>

          <Select
            value={categoryId}
            onChange={(e) => {
              setCategoryId(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All Categories</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
          <Select
            value={warrantyFilter}
            onChange={(e) => {
              setWarrantyFilter(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All Warranties</option>
            <option value="ACTIVE">Warranty Active</option>
            <option value="EXPIRING">Expiring Soon</option>
            <option value="EXPIRED">Expired</option>
            <option value="MISSING">Missing Warranty</option>
            <option value="RETIRED">Retired / Excluded</option>
          </Select>
          <Select
            value={lifecycleFilter}
            onChange={(e) => {
              setLifecycleFilter(e.target.value);
              setPage(1);
            }}
          >
            <option value="">All Lifecycle Stages</option>
            <option value="PLANNED">Planned</option>
            <option value="PROCUREMENT_REQUESTED">Procurement Requested</option>
            <option value="PROCURED">Procured</option>
            <option value="RECEIVED">Received</option>
            <option value="IN_STORE">In Store</option>
            <option value="ASSIGNED">Assigned</option>
            <option value="WORKING">Working</option>
            <option value="UNDER_REPAIR">Under Repair</option>
            <option value="DAMAGED">Damaged</option>
            <option value="RETIRED">Retired</option>
            <option value="DISPOSED">Disposed</option>
            <option value="LOST">Lost</option>
          </Select>
        </div>

        {/* 1-Click Status Filter Pills */}
        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <div className="flex flex-wrap items-center gap-1.5">
            {STATUS_PILLS.map((pill) => {
              const active = statusFilter === pill.value;
              return (
                <button
                  key={pill.label}
                  onClick={() => applyStatusFilter(pill.value)}
                  className={cn(
                    "rounded-full px-3 py-1 text-xs font-medium transition-colors",
                    active
                      ? "bg-[#0066B3] text-white shadow-xs"
                      : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
                  )}
                >
                  {pill.label}
                </button>
              );
            })}
          </div>

          {hasActiveFilters && (
            <button
              onClick={clearAllFilters}
              className="text-xs font-medium text-[#0066B3] hover:underline dark:text-sky-400"
            >
              Reset filters
            </button>
          )}
        </div>

        {notice && (
          <div className="rounded-lg bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">
            {notice}
          </div>
        )}
      </Card>

      {/* Asset Table */}
      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold text-slate-500 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-400">
              <tr>
                <th className="cursor-pointer px-4 py-3" onClick={() => toggleSort("asset_id")}>
                  <span className="inline-flex items-center gap-1">
                    Asset ID <ArrowUpDown className="h-3 w-3" />
                  </span>
                </th>
                <th className="cursor-pointer px-4 py-3" onClick={() => toggleSort("name")}>
                  <span className="inline-flex items-center gap-1">
                    Device <ArrowUpDown className="h-3 w-3" />
                  </span>
                </th>
                <th className="px-4 py-3">Assigned To</th>
                <th className="px-4 py-3">Location</th>
                <th className="hidden px-4 py-3 md:table-cell">Specs</th>
                <th className="cursor-pointer px-4 py-3" onClick={() => toggleSort("status")}>
                  <span className="inline-flex items-center gap-1">
                    Status <ArrowUpDown className="h-3 w-3" />
                  </span>
                </th>
                <th className="cursor-pointer px-4 py-3" onClick={() => toggleSort("warranty_end")}>
                  <span className="inline-flex items-center gap-1">
                    Warranty <ArrowUpDown className="h-3 w-3" />
                  </span>
                </th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {loading ? (
                <tr>
                  <td colSpan={8} className="px-4 py-12 text-center text-sm text-slate-500">
                    Loading assets...
                  </td>
                </tr>
              ) : !data || data.items.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-12 text-center text-sm text-slate-500">
                    No assets match your current filters.
                  </td>
                </tr>
              ) : (
                data.items.map((a) => (
                  <tr key={a.id} className="hover:bg-slate-50/80 dark:hover:bg-slate-800/40">
                    <td className="px-4 py-3 font-mono text-xs font-bold text-[#0066B3] dark:text-sky-400">
                      <Link to={`/assets/${a.asset_id}`} className="hover:underline">
                        {a.asset_id}
                      </Link>
                    </td>
                    <td className="px-4 py-3">
                      <Link
                        to={`/assets/${a.asset_id}`}
                        className="font-medium text-slate-900 hover:text-[#0066B3] dark:text-slate-100"
                      >
                        {a.name}
                      </Link>
                      <p className="text-xs text-slate-400">SN: {a.serial_number}</p>
                    </td>
                    <td className="px-4 py-3 text-xs">
                      {a.assigned_to_name ? (
                        <span
                          className={cn(
                            "font-medium",
                            a.assigned_to_name === "SCRAP"
                              ? "text-slate-500"
                              : a.assigned_to_name === "IT STOCK"
                                ? "text-blue-700 dark:text-blue-400"
                                : "text-slate-800 dark:text-slate-200"
                          )}
                        >
                          {a.assigned_to_name}
                        </span>
                      ) : (
                        <span className="text-slate-400">Unassigned</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-600 dark:text-slate-300">{a.location.name}</td>
                    <td className="hidden px-4 py-3 text-xs text-slate-500 dark:text-slate-400 md:table-cell">
                      {formatQuickSpecs(a.description)}
                    </td>
                    <td className="px-4 py-3">
                      <AssetStatusBadge status={a.status} />
                      {a.lifecycle_stage && a.lifecycle_stage !== a.status && (
                        <div className="mt-1">
                          <LifecycleStageBadge stage={a.lifecycle_stage} />
                        </div>
                      )}
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-600 dark:text-slate-400">
                      <div className="space-y-1">
                        <div>{formatDate(a.warranty_end)}</div>
                        <WarrantyBadge state={a.warranty_state} daysRemaining={a.warranty_days_remaining} />
                      </div>
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="inline-flex items-center gap-1">
                        <Link
                          to={`/assets/${a.asset_id}`}
                          title="View Details"
                          className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-[#0066B3] dark:hover:bg-slate-800"
                        >
                          <Eye className="h-4 w-4" />
                        </Link>
                        <button
                          onClick={() => setQrAsset(a)}
                          title="QR Label"
                          className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-[#009E49] dark:hover:bg-slate-800"
                        >
                          <QrCode className="h-4 w-4" />
                        </button>
                        {canDelete && (
                          <button
                            onClick={() => {
                              setDeleteErr("");
                              setDeleteTarget(a);
                            }}
                            title="Delete Asset"
                            aria-label={`Delete ${a.asset_id}`}
                            className="rounded-lg p-1.5 text-slate-500 hover:bg-red-50 hover:text-red-600 dark:hover:bg-red-950/40 dark:hover:text-red-400"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination */}
        {data && data.total > 0 && (
          <div className="flex flex-col items-center justify-between gap-3 border-t border-slate-200 px-4 py-3 text-xs text-slate-500 dark:border-slate-800 sm:flex-row">
            <span>
              Showing <strong>{data.items.length}</strong> of <strong>{data.total}</strong> assets
              {data.total_pages > 1 ? ` (Page ${data.page} of ${data.total_pages})` : ""}
            </span>
            {data.total_pages > 1 && (
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={page <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                >
                  <ChevronLeft className="h-3.5 w-3.5" /> Previous
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={page >= data.total_pages}
                  onClick={() => setPage((p) => p + 1)}
                >
                  Next <ChevronRight className="h-3.5 w-3.5" />
                </Button>
              </div>
            )}
          </div>
        )}
      </Card>

      <QRLabelModal asset={qrAsset} open={!!qrAsset} onClose={() => setQrAsset(null)} />

      <Modal
        open={!!deleteTarget}
        onClose={() => !deleting && setDeleteTarget(null)}
        title={`Delete Asset — ${deleteTarget?.asset_id || ""}`}
      >
        <div className="space-y-4">
          {deleteErr && (
            <div className="rounded-lg bg-red-50 p-2.5 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-300">
              {deleteErr}
            </div>
          )}
          <p className="text-sm text-slate-600 dark:text-slate-300">
            Are you sure you want to delete <strong>{deleteTarget?.name}</strong> (
            <span className="font-mono font-semibold">{deleteTarget?.asset_id}</span>)?
          </p>
          <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-300">
            This removes the asset from active CMRL registers, dashboards, and reports while preserving historical audit logs and maintenance records.
          </p>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" disabled={deleting} onClick={() => setDeleteTarget(null)}>
              Cancel
            </Button>
            <Button
              type="button"
              variant="danger"
              disabled={deleting}
              onClick={async () => {
                if (!deleteTarget) return;
                setDeleting(true);
                setDeleteErr("");
                try {
                  await api.delete(`/assets/${deleteTarget.asset_id}`);
                  const deletedId = deleteTarget.asset_id;
                  setDeleteTarget(null);
                  setNotice(`Asset ${deletedId} has been deleted from active registers.`);
                  await fetchAssets();
                } catch (err) {
                  setDeleteErr(getApiErrorMessage(err, "Failed to delete asset"));
                } finally {
                  setDeleting(false);
                }
              }}
            >
              {deleting ? "Deleting..." : "Confirm Delete"}
            </Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}
