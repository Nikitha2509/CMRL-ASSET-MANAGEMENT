import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  ArrowUpDown,
  ChevronLeft,
  ChevronRight,
  Download,
  Eye,
  FileCheck2,
  Plus,
  QrCode,
  Search,
  ShieldAlert,
  Trash2,
  Upload,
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

  // Controlled CSV/Excel Import Modal
  const [importOpen, setImportOpen] = useState(false);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importLoading, setImportLoading] = useState(false);
  const [importErr, setImportErr] = useState("");
  const [importPreview, setImportPreview] = useState<{
    filename: string;
    total_rows: number;
    valid_count: number;
    error_count: number;
    warning_count: number;
    confirm_token: string | null;
    error_report_csv: string;
    rows: {
      row_number: number;
      name: string;
      category_code: string;
      serial_number: string;
      location_code: string;
      status: string;
      valid: boolean;
      errors: string[];
      warnings: string[];
    }[];
  } | null>(null);

  // Data Quality Modal
  const [dqOpen, setDqOpen] = useState(false);
  const [dqLoading, setDqLoading] = useState(false);
  const [dqResult, setDqResult] = useState<{
    summary: {
      total_assets_scanned: number;
      assets_with_issues: number;
      missing_serial_number: number;
      duplicate_serial_number: number;
      invalid_warranty_dates: number;
      missing_warranty_dates: number;
      missing_owner_on_working: number;
      lifecycle_status_mismatch: number;
      missing_department_or_cost: number;
    };
    items: { asset_id: string; name: string; location_name: string; status: string; issues: string[] }[];
  } | null>(null);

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

  const openDataQuality = async () => {
    setDqOpen(true);
    setDqLoading(true);
    try {
      const res = await api.get("/assets/data-quality");
      setDqResult(res.data);
    } finally {
      setDqLoading(false);
    }
  };

  const handleImportPreview = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!importFile) return;
    setImportErr("");
    setImportLoading(true);
    try {
      const form = new FormData();
      form.append("file", importFile);
      const res = await api.post("/assets/import/preview", form, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      setImportPreview(res.data);
    } catch (err) {
      setImportErr(getApiErrorMessage(err, "Failed to preview import file"));
    } finally {
      setImportLoading(false);
    }
  };

  const handleImportCommit = async () => {
    if (!importPreview?.confirm_token) return;
    setImportErr("");
    setImportLoading(true);
    try {
      const res = await api.post<{ imported_count: number; asset_ids: string[] }>("/assets/import/commit", {
        confirm_token: importPreview.confirm_token,
      });
      setImportOpen(false);
      setImportPreview(null);
      setImportFile(null);
      setNotice(`Imported ${res.data.imported_count} assets cleanly (${res.data.asset_ids.join(", ")}).`);
      await fetchAssets();
    } catch (err) {
      setImportErr(getApiErrorMessage(err, "Failed to commit asset import"));
    } finally {
      setImportLoading(false);
    }
  };

  const downloadErrorReport = () => {
    if (!importPreview?.error_report_csv) return;
    const blob = new Blob([importPreview.error_report_csv], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "cmrl_import_errors.csv";
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="All Assets"
        subtitle="Browse, search, and export CMRL IT devices"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" size="sm" onClick={openDataQuality}>
              <ShieldAlert className="h-3.5 w-3.5" /> Data Quality
            </Button>
            {canRegister && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  setImportPreview(null);
                  setImportFile(null);
                  setImportErr("");
                  setImportOpen(true);
                }}
              >
                <Upload className="h-3.5 w-3.5" /> Import CSV/Excel
              </Button>
            )}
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
              aria-label="Search assets"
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
            aria-label="Filter by location"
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
            aria-label="Filter by category"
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
            aria-label="Filter by warranty state"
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
            aria-label="Filter by lifecycle stage"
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
                          aria-label={`View details for ${a.asset_id}`}
                          className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-[#0066B3] dark:hover:bg-slate-800"
                        >
                          <Eye className="h-4 w-4" />
                        </Link>
                        <button
                          type="button"
                          onClick={() => setQrAsset(a)}
                          title="QR Label"
                          aria-label={`Print QR label for ${a.asset_id}`}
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

      {/* Controlled CSV / Excel Import Modal */}
      <Modal
        open={importOpen}
        onClose={() => !importLoading && setImportOpen(false)}
        title="Bulk Asset Import (Preview & Validation)"
        maxWidth="max-w-3xl"
      >
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-sky-200 bg-sky-50/70 p-3 text-xs text-slate-700 dark:border-sky-900 dark:bg-sky-950/30 dark:text-slate-300">
            <span>
              Upload a <strong>.csv</strong> or <strong>.xlsx</strong> file (up to 500 rows, max 10 MB). Every row is validated before any records are written.
            </span>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => downloadAuthorizedFile("/api/assets/import/template", "cmrl_asset_import_template.csv")}
            >
              <Download className="h-3.5 w-3.5" /> CSV Template
            </Button>
          </div>

          {importErr && (
            <div role="alert" className="rounded-lg bg-red-50 p-2.5 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-300">
              {importErr}
            </div>
          )}

          <form onSubmit={handleImportPreview} className="flex flex-wrap items-center gap-3">
            <label htmlFor="asset-import-file" className="sr-only">
              Select CSV or Excel file
            </label>
            <Input
              id="asset-import-file"
              type="file"
              accept=".csv,.xlsx"
              onChange={(e) => {
                setImportFile(e.target.files?.[0] || null);
                setImportPreview(null);
              }}
              className="flex-1"
            />
            <Button type="submit" disabled={!importFile || importLoading}>
              {importLoading ? "Validating..." : "Preview & Validate"}
            </Button>
          </form>

          {importPreview && (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 text-xs">
                <div className="rounded border p-2.5 dark:border-slate-800">
                  <p className="text-slate-500">Total Rows</p>
                  <p className="text-lg font-bold">{importPreview.total_rows}</p>
                </div>
                <div className="rounded border border-emerald-200 bg-emerald-50/60 p-2.5 dark:border-emerald-900 dark:bg-emerald-950/20">
                  <p className="text-emerald-700 dark:text-emerald-300">Valid Ready</p>
                  <p className="text-lg font-bold text-emerald-700 dark:text-emerald-300">{importPreview.valid_count}</p>
                </div>
                <div className="rounded border border-red-200 bg-red-50/60 p-2.5 dark:border-red-900 dark:bg-red-950/20">
                  <p className="text-red-700 dark:text-red-300">Errors</p>
                  <p className="text-lg font-bold text-red-700 dark:text-red-300">{importPreview.error_count}</p>
                </div>
                <div className="rounded border border-amber-200 bg-amber-50/60 p-2.5 dark:border-amber-900 dark:bg-amber-950/20">
                  <p className="text-amber-700 dark:text-amber-300">Warnings</p>
                  <p className="text-lg font-bold text-amber-700 dark:text-amber-300">{importPreview.warning_count}</p>
                </div>
              </div>

              <div className="max-h-60 overflow-y-auto rounded-lg border border-slate-200 dark:border-slate-800">
                <table className="w-full text-left text-xs">
                  <thead className="border-b bg-slate-50 text-slate-500 dark:border-slate-800 dark:bg-slate-950">
                    <tr>
                      <th className="px-3 py-2">Row</th>
                      <th className="px-3 py-2">Asset / SN</th>
                      <th className="px-3 py-2">Cat / Loc</th>
                      <th className="px-3 py-2">Validation</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {importPreview.rows.map((r) => (
                      <tr key={r.row_number}>
                        <td className="px-3 py-2 font-mono">{r.row_number}</td>
                        <td className="px-3 py-2">
                          <span className="font-semibold">{r.name || "—"}</span>
                          <span className="block font-mono text-[11px] text-slate-400">{r.serial_number || "No SN"}</span>
                        </td>
                        <td className="px-3 py-2 font-mono">{r.category_code || "—"} / {r.location_code || "—"}</td>
                        <td className="px-3 py-2">
                          {r.valid ? (
                            <span className="font-semibold text-emerald-600">
                              Valid{r.warnings.length > 0 ? ` (${r.warnings.join("; ")})` : ""}
                            </span>
                          ) : (
                            <span className="font-medium text-red-600">{r.errors.join("; ")}</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 pt-2">
                <div>
                  {importPreview.error_count > 0 && (
                    <Button type="button" variant="outline" size="sm" onClick={downloadErrorReport}>
                      <Download className="h-3.5 w-3.5" /> Download Error Report CSV
                    </Button>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <Button type="button" variant="outline" onClick={() => setImportOpen(false)}>
                    Cancel
                  </Button>
                  <Button
                    type="button"
                    disabled={importPreview.valid_count === 0 || !importPreview.confirm_token || importLoading}
                    onClick={handleImportCommit}
                  >
                    <FileCheck2 className="h-4 w-4" /> Confirm &amp; Import {importPreview.valid_count} Valid Assets
                  </Button>
                </div>
              </div>
            </div>
          )}
        </div>
      </Modal>

      {/* Data Quality Audit Modal */}
      <Modal
        open={dqOpen}
        onClose={() => setDqOpen(false)}
        title="Asset Data Quality Audit"
        maxWidth="max-w-3xl"
      >
        {dqLoading || !dqResult ? (
          <div className="py-10 text-center text-xs text-slate-500">Scanning active asset records...</div>
        ) : (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 text-xs">
              <div className="rounded border p-2.5 dark:border-slate-800">
                <p className="text-slate-500">Assets Scanned</p>
                <p className="text-lg font-bold">{dqResult.summary.total_assets_scanned}</p>
              </div>
              <div className="rounded border p-2.5 dark:border-slate-800">
                <p className="text-slate-500">With Findings</p>
                <p className="text-lg font-bold text-amber-600">{dqResult.summary.assets_with_issues}</p>
              </div>
              <div className="rounded border p-2.5 dark:border-slate-800">
                <p className="text-slate-500">Warranty Issues</p>
                <p className="text-lg font-bold">
                  {dqResult.summary.invalid_warranty_dates + dqResult.summary.missing_warranty_dates}
                </p>
              </div>
              <div className="rounded border p-2.5 dark:border-slate-800">
                <p className="text-slate-500">Missing Owner / Dept</p>
                <p className="text-lg font-bold">
                  {dqResult.summary.missing_owner_on_working + dqResult.summary.missing_department_or_cost}
                </p>
              </div>
            </div>

            {dqResult.items.length === 0 ? (
              <div className="rounded-lg bg-emerald-50 p-4 text-center text-xs font-medium text-emerald-700">
                No data-quality issues detected across active assets.
              </div>
            ) : (
              <div className="max-h-72 overflow-y-auto rounded-lg border border-slate-200 dark:border-slate-800">
                <table className="w-full text-left text-xs">
                  <thead className="border-b bg-slate-50 text-slate-500 dark:border-slate-800 dark:bg-slate-950">
                    <tr>
                      <th className="px-3 py-2">Asset</th>
                      <th className="px-3 py-2">Location</th>
                      <th className="px-3 py-2">Quality Findings</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {dqResult.items.map((item) => (
                      <tr key={item.asset_id}>
                        <td className="px-3 py-2">
                          <Link to={`/assets/${item.asset_id}`} className="font-mono font-bold text-[#0066B3] hover:underline">
                            {item.asset_id}
                          </Link>
                          <p className="text-[11px] text-slate-500">{item.name}</p>
                        </td>
                        <td className="px-3 py-2">{item.location_name}</td>
                        <td className="px-3 py-2 text-amber-700 dark:text-amber-300">{item.issues.join(" • ")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </Modal>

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
