import { useCallback, useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  LabelList,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Download, FileSpreadsheet, FileText } from "lucide-react";
import { api, downloadAuthorizedFile } from "@/api/client";
import { Button, Card, Input, PageHeader, Select } from "@/components/ui";
import type { Category, Department, Location } from "@/types";

const REPORT_TYPES = [
  { id: "asset_register", label: "1. Total Asset Register" },
  { id: "asset_status", label: "2. Asset Status Report" },
  { id: "station_wise", label: "3. Location-wise Asset Report" },
  { id: "category_wise", label: "4. Category-wise Asset Report" },
  { id: "fault_maintenance", label: "5. Fault & Maintenance Report" },
  { id: "asset_movement", label: "6. Asset Movement Report" },
  { id: "warranty_expiry", label: "7. Warranty Expiry & Renewal Report" },
  { id: "spare_inventory", label: "8. Spare Store Asset Buffer Report" },
  { id: "retired_assets", label: "9. Retired Asset Report" },
  { id: "service_history", label: "10. Asset Service History Report" },
  { id: "inspection_schedules", label: "11. Inspection Schedules & Overdue Report" },
  { id: "lifecycle_disposal", label: "12. Lifecycle & Disposal Report" },
  { id: "spare_parts_inventory", label: "13. Spare Parts Stock & Valuation" },
  { id: "spare_parts_usage", label: "14. Spare Parts Usage & Transactions" },
  { id: "maintenance_cost", label: "15. Maintenance Cost Breakdown" },
  { id: "budget_forecast", label: "16. Budget Forecasts & Variance" },
  { id: "replacement_candidates", label: "17. Replacement Candidates Report" },
  { id: "expenditure_summary", label: "18. Purchase / Maint / Repl Expenditure" },
  { id: "maintenance_downtime", label: "19. Maintenance Downtime Analysis" },
];

const STATUS_META: Record<string, { label: string; color: string }> = {
  WORKING: { label: "Working", color: "#16A34A" },
  IN_STORE: { label: "In Store", color: "#0284C7" },
  UNDER_REPAIR: { label: "Under Repair", color: "#D97706" },
  NOT_WORKING: { label: "Not Working", color: "#DC2626" },
  RETIRED: { label: "Retired", color: "#64748B" },
};

interface AnalyticsData {
  status_distribution: { name: string; status: string; value: number }[];
  category_distribution: { name: string; count: number }[];
  station_distribution: {
    name: string;
    working: number;
    in_store?: number;
    faulty: number;
    retired?: number;
    total: number;
  }[];
  monthly_fault_trends: { month: string; reported: number; resolved: number }[];
  warranty_overview: { bucket: string; count: number }[];
  ticket_metrics: { total: number; open: number; resolved: number; avg_resolution_hours: number };
}

interface ReportPreview {
  report_type: string;
  title: string;
  headers: string[];
  rows: (string | number)[][];
  total_rows: number;
}

function shortenLocationLabel(name: string): string {
  const parts = name.split("—");
  if (parts.length > 1) {
    const prefix = parts[0].trim();
    const rest = parts.slice(1).join("—").trim();
    return `${prefix} (${rest})`.length > 28 ? prefix : `${prefix} — ${rest}`;
  }
  return name.length > 26 ? `${name.slice(0, 25)}…` : name;
}

export function ReportsPage() {
  const [reportType, setReportType] = useState("asset_register");
  const [locationId, setLocationId] = useState("");
  const [categoryId, setCategoryId] = useState("");
  const [departmentId, setDepartmentId] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  const [locations, setLocations] = useState<Location[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [analytics, setAnalytics] = useState<AnalyticsData | null>(null);
  const [preview, setPreview] = useState<ReportPreview | null>(null);
  const [loadingPreview, setLoadingPreview] = useState(false);

  useEffect(() => {
    Promise.all([
      api.get<Location[]>("/locations"),
      api.get<Category[]>("/master/categories"),
      api.get<Department[]>("/master/departments"),
    ]).then(([lRes, cRes, dRes]) => {
      setLocations(lRes.data);
      setCategories(cRes.data);
      setDepartments(dRes.data);
    });
  }, []);

  const fetchAnalytics = useCallback(async () => {
    const res = await api.get<AnalyticsData>("/reports/analytics", {
      params: {
        location_id: locationId || undefined,
        category_id: categoryId || undefined,
      },
    });
    setAnalytics(res.data);
  }, [locationId, categoryId]);

  const fetchPreview = useCallback(async () => {
    setLoadingPreview(true);
    try {
      const res = await api.get<ReportPreview>("/reports/preview", {
        params: {
          report_type: reportType,
          location_id: locationId || undefined,
          category_id: categoryId || undefined,
          department_id: departmentId || undefined,
          date_from: dateFrom || undefined,
          date_to: dateTo || undefined,
        },
      });
      setPreview(res.data);
    } finally {
      setLoadingPreview(false);
    }
  }, [reportType, locationId, categoryId, departmentId, dateFrom, dateTo]);

  useEffect(() => {
    fetchAnalytics();
  }, [fetchAnalytics]);

  useEffect(() => {
    fetchPreview();
  }, [fetchPreview]);

  const handleExport = async (format: "csv" | "xlsx" | "pdf") => {
    const params = new URLSearchParams({ report_type: reportType, format });
    if (locationId) params.set("location_id", locationId);
    if (categoryId) params.set("category_id", categoryId);
    if (departmentId) params.set("department_id", departmentId);
    if (dateFrom) params.set("date_from", dateFrom);
    if (dateTo) params.set("date_to", dateTo);
    await downloadAuthorizedFile(`/api/reports/export?${params.toString()}`, `cmrl_${reportType}.${format}`);
  };

  const nonZeroStatuses = (analytics?.status_distribution || [])
    .filter((s) => s.value > 0)
    .map((s) => ({
      ...s,
      label: STATUS_META[s.status]?.label || s.name,
      color: STATUS_META[s.status]?.color || "#64748B",
    }));
  const totalStatusAssets = nonZeroStatuses.reduce((sum, s) => sum + s.value, 0);

  const locationChartData = (analytics?.station_distribution || []).map((loc) => ({
    ...loc,
    shortName: shortenLocationLabel(loc.name),
    in_store: loc.in_store ?? 0,
    retired: loc.retired ?? 0,
  }));
  const locationChartHeight = Math.max(240, locationChartData.length * 36);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Reports"
        subtitle="Visual summaries and downloadable CSV, Excel, and PDF reports"
      />

      {/* Filters */}
      <Card className="p-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-600 dark:text-slate-300">Location</label>
            <Select value={locationId} onChange={(e) => setLocationId(e.target.value)}>
              <option value="">All Locations</option>
              {locations.map((l) => (
                <option key={l.id} value={l.id}>
                  {l.name}
                </option>
              ))}
            </Select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-600 dark:text-slate-300">Category</label>
            <Select value={categoryId} onChange={(e) => setCategoryId(e.target.value)}>
              <option value="">All Categories</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-600 dark:text-slate-300">Department</label>
            <Select value={departmentId} onChange={(e) => setDepartmentId(e.target.value)}>
              <option value="">All Departments</option>
              {departments.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </Select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-600 dark:text-slate-300">From Date</label>
            <Input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-600 dark:text-slate-300">To Date</label>
            <Input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} />
          </div>
        </div>
      </Card>

      {/* Analytics Charts Grid */}
      {analytics && (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
          {/* 1. Asset Status Breakdown */}
          <Card className="p-5">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">Asset Status Breakdown</h3>
              <span className="text-xs font-medium text-slate-400">{totalStatusAssets} total</span>
            </div>

            {nonZeroStatuses.length === 0 ? (
              <div className="flex h-56 items-center justify-center text-xs text-slate-500">No assets to display.</div>
            ) : (
              <div className="grid grid-cols-1 items-center gap-4 sm:grid-cols-2">
                <div className="relative h-52">
                  <ResponsiveContainer width="100%" height="100%">
                    <PieChart>
                      <Pie
                        data={nonZeroStatuses}
                        dataKey="value"
                        nameKey="label"
                        cx="50%"
                        cy="50%"
                        innerRadius={50}
                        outerRadius={78}
                        paddingAngle={3}
                      >
                        {nonZeroStatuses.map((entry) => (
                          <Cell key={entry.status} fill={entry.color} />
                        ))}
                      </Pie>
                      <Tooltip formatter={(val: number, name: string) => [`${val} assets`, name]} />
                    </PieChart>
                  </ResponsiveContainer>
                  <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
                    <span className="text-2xl font-bold text-slate-900 dark:text-slate-100">{totalStatusAssets}</span>
                    <span className="text-[11px] text-slate-400">Assets</span>
                  </div>
                </div>

                <div className="space-y-2.5">
                  {nonZeroStatuses.map((item) => {
                    const pct = totalStatusAssets > 0 ? Math.round((item.value / totalStatusAssets) * 100) : 0;
                    return (
                      <div
                        key={item.status}
                        className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50/70 px-3 py-2 text-xs dark:border-slate-800 dark:bg-slate-950"
                      >
                        <span className="flex items-center gap-2 font-medium text-slate-700 dark:text-slate-200">
                          <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: item.color }} />
                          {item.label}
                        </span>
                        <span className="font-semibold text-slate-900 dark:text-slate-100">
                          {item.value} <span className="font-normal text-slate-400">({pct}%)</span>
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </Card>

          {/* 2. Assets by Category */}
          <Card className="p-5">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">Assets by Category</h3>
              <span className="text-xs font-medium text-slate-400">
                {analytics.category_distribution.length}{" "}
                {analytics.category_distribution.length === 1 ? "category" : "categories"}
              </span>
            </div>
            {analytics.category_distribution.length === 0 ? (
              <div className="flex h-52 items-center justify-center text-xs text-slate-500">No categories found.</div>
            ) : (
              <div className="h-52">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={analytics.category_distribution}
                    layout="vertical"
                    margin={{ top: 8, right: 36, left: 8, bottom: 8 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" strokeOpacity={0.2} horizontal={false} />
                    <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11 }} />
                    <YAxis type="category" dataKey="name" width={110} tick={{ fontSize: 12 }} />
                    <Tooltip formatter={(val: number) => [`${val} assets`, "Count"]} />
                    <Bar dataKey="count" name="Assets" fill="#0066B3" radius={[0, 6, 6, 0]} barSize={26} maxBarSize={32}>
                      <LabelList dataKey="count" position="right" style={{ fontSize: 12, fontWeight: 600, fill: "#334155" }} />
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </Card>

          {/* 3. Assets by Location */}
          <Card className="p-5">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">Assets by Location</h3>
              <span className="text-xs text-slate-400">Working, Store, Repair &amp; Retired</span>
            </div>
            {locationChartData.length === 0 ? (
              <div className="flex h-60 items-center justify-center text-xs text-slate-500">No location data.</div>
            ) : (
              <div style={{ height: locationChartHeight }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={locationChartData}
                    layout="vertical"
                    margin={{ top: 4, right: 20, left: 4, bottom: 4 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" strokeOpacity={0.2} horizontal={false} />
                    <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11 }} />
                    <YAxis type="category" dataKey="shortName" width={165} tick={{ fontSize: 11 }} />
                    <Tooltip />
                    <Legend wrapperStyle={{ fontSize: 11 }} />
                    <Bar dataKey="working" name="Working" stackId="loc" fill="#16A34A" barSize={16} />
                    <Bar dataKey="in_store" name="In Store" stackId="loc" fill="#0284C7" barSize={16} />
                    <Bar dataKey="faulty" name="Repair / Issue" stackId="loc" fill="#DC2626" barSize={16} />
                    <Bar dataKey="retired" name="Retired" stackId="loc" fill="#64748B" barSize={16} radius={[0, 4, 4, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </Card>

          {/* 4. Monthly Issues & Resolutions */}
          <Card className="p-5">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">Monthly Repairs &amp; Issues</h3>
              <span className="text-xs text-slate-400">Last 6 months</span>
            </div>
            <div style={{ height: locationChartHeight }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={analytics.monthly_fault_trends} margin={{ top: 10, right: 16, left: -12, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" strokeOpacity={0.2} vertical={false} />
                  <XAxis dataKey="month" tick={{ fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Legend wrapperStyle={{ fontSize: 11 }} />
                  <Bar dataKey="reported" name="Issues Reported" fill="#EF4444" radius={[4, 4, 0, 0]} barSize={18} />
                  <Bar dataKey="resolved" name="Resolved" fill="#10B981" radius={[4, 4, 0, 0]} barSize={18} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </Card>

          {/* 5. Warranty Overview */}
          <Card className="p-5 lg:col-span-2">
            <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
              <div>
                <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">Warranty Expiry Overview</h3>
                <p className="text-xs text-slate-500">
                  Average repair time:{" "}
                  <strong>{analytics.ticket_metrics.avg_resolution_hours} hours</strong> ({analytics.ticket_metrics.resolved}{" "}
                  resolved of {analytics.ticket_metrics.total} total tickets)
                </p>
              </div>
            </div>
            <div className="mt-4 h-52">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={analytics.warranty_overview} margin={{ top: 18, right: 16, left: -12, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" strokeOpacity={0.2} vertical={false} />
                  <XAxis dataKey="bucket" tick={{ fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                  <Tooltip formatter={(val: number) => [`${val} assets`, "Count"]} />
                  <Bar dataKey="count" name="Assets" fill="#009E49" radius={[6, 6, 0, 0]} maxBarSize={56}>
                    <LabelList dataKey="count" position="top" style={{ fontSize: 11, fontWeight: 600, fill: "#475569" }} />
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </Card>
        </div>
      )}

      {/* Report Generator & Export Table */}
      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-wrap items-center gap-3">
            <label className="text-xs font-semibold text-slate-600 dark:text-slate-300">Report:</label>
            <Select
              value={reportType}
              onChange={(e) => setReportType(e.target.value)}
              className="w-72"
            >
              {REPORT_TYPES.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.label}
                </option>
              ))}
            </Select>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" size="sm" onClick={() => handleExport("csv")}>
              <Download className="h-3.5 w-3.5" /> CSV
            </Button>
            <Button variant="secondary" size="sm" onClick={() => handleExport("xlsx")}>
              <FileSpreadsheet className="h-3.5 w-3.5" /> Excel (.xlsx)
            </Button>
            <Button size="sm" onClick={() => handleExport("pdf")}>
              <FileText className="h-3.5 w-3.5" /> PDF
            </Button>
          </div>
        </div>

        <div className="overflow-x-auto">
          {loadingPreview ? (
            <div className="p-10 text-center text-sm text-slate-500">Loading report preview...</div>
          ) : !preview || preview.rows.length === 0 ? (
            <div className="p-10 text-center text-sm text-slate-500">No rows match the selected filters.</div>
          ) : (
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 text-slate-500 dark:border-slate-800 dark:bg-slate-950">
                <tr>
                  {preview.headers.map((h) => (
                    <th key={h} className="px-4 py-3 font-semibold">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {preview.rows.slice(0, 50).map((row, rIdx) => (
                  <tr key={rIdx} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                    {row.map((cell, cIdx) => (
                      <td key={cIdx} className="px-4 py-2.5 whitespace-nowrap">
                        {String(cell)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        {preview && preview.total_rows > 50 && (
          <div className="border-t border-slate-200 px-4 py-2 text-xs text-slate-500 dark:border-slate-800">
            Showing first 50 of {preview.total_rows} rows. Export CSV, Excel, or PDF for the complete report.
          </div>
        )}
      </Card>
    </div>
  );
}
