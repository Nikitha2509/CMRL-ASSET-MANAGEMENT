import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowDownLeft,
  ArrowUpRight,
  Check,
  Download,
  FileSpreadsheet,
  FileText,
  PackagePlus,
  Search,
  X,
} from "lucide-react";
import { api, downloadAuthorizedFile, getApiErrorMessage } from "@/api/client";
import { Button, Card, Input, Modal, PageHeader, Select, Textarea } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { cn, formatCurrencyINR, formatDateTime } from "@/lib/utils";
import type { Location, SpareCategory, SparePart, SpareStockTransaction, Vendor } from "@/types";

interface SpareListResponse {
  items: SparePart[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
  summary: {
    total_skus: number;
    total_units: number;
    total_reserved: number;
    total_valuation: number;
    low_stock_count: number;
    reorder_needed_count: number;
  };
}

export function SparePartsPage() {
  const { hasRole } = useAuth();
  const canManage = hasRole("ADMIN", "STORE_KEEPER");
  const canOperate = hasRole("ADMIN", "STORE_KEEPER", "TECHNICIAN");
  const isAdmin = hasRole("ADMIN");

  const [data, setData] = useState<SpareListResponse | null>(null);
  const [categories, setCategories] = useState<SpareCategory[]>([]);
  const [transactions, setTransactions] = useState<SpareStockTransaction[]>([]);
  const [locations, setLocations] = useState<Location[]>([]);
  const [vendors, setVendors] = useState<Vendor[]>([]);
  const [loading, setLoading] = useState(true);

  const [tab, setTab] = useState<"catalog" | "transactions">("catalog");
  const [search, setSearch] = useState("");
  const [catId, setCatId] = useState("");
  const [lowStockOnly, setLowStockOnly] = useState(false);
  const [notice, setNotice] = useState("");

  // Create Spare Part Modal
  const [createOpen, setCreateOpen] = useState(false);
  const [pName, setPName] = useState("");
  const [pCatId, setPCatId] = useState("");
  const [pMfg, setPMfg] = useState("");
  const [pNum, setPNum] = useState("");
  const [pUom, setPUom] = useState("PCS");
  const [pCost, setPCost] = useState("0");
  const [pQty, setPQty] = useState("1");
  const [pMin, setPMin] = useState("2");
  const [pReord, setPReord] = useState("4");
  const [pBin, setPBin] = useState("");
  const [pCompatCats, setPCompatCats] = useState("");
  const [pCompatMods, setPCompatMods] = useState("");
  const [createErr, setCreateErr] = useState("");

  // Stock Operation Modal
  const [opPart, setOpPart] = useState<SparePart | null>(null);
  const [opType, setOpType] = useState("STOCK_IN");
  const [opQty, setOpQty] = useState("1");
  const [opToLocId, setOpToLocId] = useState("");
  const [opRef, setOpRef] = useState("");
  const [opRemarks, setOpRemarks] = useState("");
  const [opErr, setOpErr] = useState("");

  const fetchAll = useCallback(async () => {
    setLoading(true);
    try {
      const [pRes, tRes] = await Promise.all([
        api.get<SpareListResponse>("/spare-parts", {
          params: {
            search: search || undefined,
            spare_category_id: catId || undefined,
            low_stock_only: lowStockOnly || undefined,
            page_size: 100,
          },
        }),
        api.get<SpareStockTransaction[]>("/spare-parts/transactions", { params: { limit: 60 } }),
      ]);
      setData(pRes.data);
      setTransactions(tRes.data);
    } finally {
      setLoading(false);
    }
  }, [search, catId, lowStockOnly]);

  useEffect(() => {
    fetchAll();
  }, [fetchAll]);

  useEffect(() => {
    Promise.all([
      api.get<SpareCategory[]>("/spare-parts/categories"),
      api.get<Location[]>("/locations"),
      api.get<Vendor[]>("/master/vendors"),
    ]).then(([cRes, lRes, vRes]) => {
      setCategories(cRes.data);
      setLocations(lRes.data);
      setVendors(vRes.data);
      if (cRes.data[0]) setPCatId(String(cRes.data[0].id));
    });
  }, []);

  const handleCreatePart = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreateErr("");
    try {
      await api.post("/spare-parts", {
        name: pName,
        spare_category_id: Number(pCatId),
        manufacturer: pMfg,
        part_number: pNum,
        unit_of_measure: pUom,
        unit_cost: Number(pCost || 0),
        quantity_on_hand: Number(pQty || 0),
        minimum_stock: Number(pMin || 0),
        reorder_quantity: Number(pReord || 0),
        shelf_bin: pBin || null,
        compatible_categories: pCompatCats ? pCompatCats.split(",").map((s) => s.trim().toUpperCase()).filter(Boolean) : [],
        compatible_models: pCompatMods ? pCompatMods.split(",").map((s) => s.trim()).filter(Boolean) : [],
      });
      setCreateOpen(false);
      setPName("");
      setPNum("");
      setNotice("New spare part SKU registered.");
      fetchAll();
    } catch (err) {
      setCreateErr(getApiErrorMessage(err, "Failed to add spare part"));
    }
  };

  const openStockOp = (part: SparePart, defaultType: string) => {
    setOpPart(part);
    setOpType(defaultType);
    setOpQty("1");
    setOpToLocId("");
    setOpRef("");
    setOpRemarks("");
    setOpErr("");
  };

  const handleStockOp = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!opPart) return;
    setOpErr("");
    try {
      const res = await api.post<SpareStockTransaction>(`/spare-parts/${opPart.id}/operations`, {
        transaction_type: opType,
        quantity: Number(opQty),
        to_location_id: opToLocId ? Number(opToLocId) : null,
        reference_no: opRef || null,
        remarks: opRemarks || null,
      });
      setOpPart(null);
      setNotice(`Transaction ${res.data.transaction_number} (${res.data.approval_status}) recorded.`);
      fetchAll();
    } catch (err) {
      setOpErr(getApiErrorMessage(err, "Stock operation failed"));
    }
  };

  const handleTxnDecision = async (txnId: number, action: "APPROVE" | "REJECT") => {
    await api.post(`/spare-parts/transactions/${txnId}/decision`, { action });
    fetchAll();
  };

  const handleExport = async (fmt: "csv" | "xlsx" | "pdf") => {
    const params = new URLSearchParams({ format: fmt });
    if (catId) params.set("spare_category_id", catId);
    if (lowStockOnly) params.set("low_stock_only", "true");
    await downloadAuthorizedFile(`/api/spare-parts/export?${params.toString()}`, `cmrl_spare_parts.${fmt}`);
  };

  const s = data?.summary;

  return (
    <div className="space-y-5">
      <PageHeader
        title="Spare Parts Inventory & Store Control"
        subtitle="Manage SKU stock levels, reservations for repair tickets, compatibility mappings, valuation & immutable transaction ledger"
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
            {canManage && (
              <Button size="sm" onClick={() => setCreateOpen(true)}>
                <PackagePlus className="h-4 w-4" /> Add Spare SKU
              </Button>
            )}
          </>
        }
      />

      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200">
          {notice}
        </div>
      )}

      {/* Valuation & Stock KPIs */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">Active SKUs</p>
          <p className="mt-1 text-2xl font-bold text-[#0066B3]">{s?.total_skus ?? "—"}</p>
        </Card>
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">Total On-Hand / Reserved</p>
          <p className="mt-1 text-2xl font-bold text-slate-900 dark:text-slate-100">
            {s ? `${s.total_units} / ${s.total_reserved}` : "—"}
          </p>
        </Card>
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">Inventory Valuation</p>
          <p className="mt-1 text-2xl font-bold text-emerald-600">{s ? formatCurrencyINR(s.total_valuation) : "—"}</p>
        </Card>
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">Low-Stock SKUs</p>
          <p className="mt-1 text-2xl font-bold text-red-600">{s?.low_stock_count ?? "—"}</p>
        </Card>
        <Card className="p-4">
          <p className="text-xs font-medium text-slate-500">At Reorder Point</p>
          <p className="mt-1 text-2xl font-bold text-amber-600">{s?.reorder_needed_count ?? "—"}</p>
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
              placeholder="Search SKU, barcode, part name, part number..."
              className="pl-9"
            />
          </div>
          <Select value={catId} onChange={(e) => setCatId(e.target.value)}>
            <option value="">All Spare Categories</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </Select>
          <label className="flex items-center gap-2 text-xs font-semibold">
            <input type="checkbox" checked={lowStockOnly} onChange={(e) => setLowStockOnly(e.target.checked)} />
            Low-Stock Alerts Only
          </label>
        </div>
      </Card>

      {/* Tabs */}
      <Card className="overflow-hidden">
        <div className="flex border-b border-slate-200 bg-slate-50 px-4 dark:border-slate-800 dark:bg-slate-950">
          {[
            { id: "catalog", label: `Spare Parts Catalog (${data?.items.length ?? 0})` },
            { id: "transactions", label: `Immutable Stock Ledger (${transactions.length})` },
          ].map((t) => (
            <button
              key={t.id}
              onClick={() => setTab(t.id as typeof tab)}
              className={cn(
                "border-b-2 px-4 py-3 text-xs font-semibold transition-colors",
                tab === t.id ? "border-[#0066B3] text-[#0066B3] dark:text-sky-400" : "border-transparent text-slate-500"
              )}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="overflow-x-auto">
          {loading ? (
            <div className="p-10 text-center text-sm text-slate-500">Loading spare parts inventory...</div>
          ) : tab === "catalog" ? (
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 text-slate-500 dark:border-slate-800 dark:bg-slate-950">
                <tr>
                  <th className="px-4 py-3">SKU / Part No</th>
                  <th className="px-4 py-3">Spare Item &amp; Compatibility</th>
                  <th className="px-4 py-3">On Hand / Res / Avail</th>
                  <th className="px-4 py-3">Unit Cost / Valuation</th>
                  <th className="px-4 py-3">Shelf / Bin</th>
                  <th className="px-4 py-3">Status</th>
                  {canOperate && <th className="px-4 py-3 text-right">Stock Ops</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {(data?.items || []).map((sp) => (
                  <tr key={sp.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                    <td className="px-4 py-3">
                      <span className="font-mono font-bold text-[#0066B3] dark:text-sky-400">{sp.sku}</span>
                      <span className="block font-mono text-[10px] text-slate-400">{sp.part_number}</span>
                    </td>
                    <td className="px-4 py-3">
                      <p className="font-semibold text-slate-900 dark:text-slate-100">{sp.name}</p>
                      <p className="text-[11px] text-slate-500">
                        {sp.manufacturer} • {sp.category_name}
                        {sp.compatible_categories.length > 0 && ` • Fits: ${sp.compatible_categories.join(", ")}`}
                      </p>
                    </td>
                    <td className="px-4 py-3 font-mono">
                      <strong>{sp.quantity_on_hand}</strong> / <span className="text-amber-600">{sp.reserved_quantity}</span> /{" "}
                      <strong className={sp.is_low_stock ? "text-red-600" : "text-emerald-600"}>{sp.available_quantity}</strong>{" "}
                      <span className="text-[10px] text-slate-400">{sp.unit_of_measure}</span>
                    </td>
                    <td className="px-4 py-3 font-mono">
                      <span>{formatCurrencyINR(sp.unit_cost)}</span>
                      <span className="block text-[10px] text-slate-400">Val: {formatCurrencyINR(sp.stock_valuation)}</span>
                    </td>
                    <td className="px-4 py-3">{sp.shelf_bin || sp.storage_location || "2F Store"}</td>
                    <td className="px-4 py-3">
                      {sp.is_low_stock ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-red-50 px-2 py-0.5 font-semibold text-red-700 dark:bg-red-950/50 dark:text-red-300">
                          <AlertTriangle className="h-3 w-3" /> Low Stock (min {sp.minimum_stock})
                        </span>
                      ) : sp.is_reorder_needed ? (
                        <span className="inline-flex rounded-full bg-amber-50 px-2 py-0.5 font-semibold text-amber-700">
                          Reorder (&le;{sp.reorder_quantity})
                        </span>
                      ) : (
                        <span className="inline-flex rounded-full bg-emerald-50 px-2 py-0.5 font-semibold text-emerald-700">
                          Healthy
                        </span>
                      )}
                    </td>
                    {canOperate && (
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex gap-1">
                          {canManage && (
                            <Button size="sm" variant="outline" onClick={() => openStockOp(sp, "STOCK_IN")}>
                              <ArrowDownLeft className="h-3.5 w-3.5" /> In
                            </Button>
                          )}
                          <Button size="sm" onClick={() => openStockOp(sp, "ISSUE")}>
                            <ArrowUpRight className="h-3.5 w-3.5" /> Issue / Op
                          </Button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 text-slate-500 dark:border-slate-800 dark:bg-slate-950">
                <tr>
                  <th className="px-4 py-3">Txn #</th>
                  <th className="px-4 py-3">SKU / Part</th>
                  <th className="px-4 py-3">Type</th>
                  <th className="px-4 py-3">Qty (Before &rarr; After)</th>
                  <th className="px-4 py-3">Total Cost</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Actor / Timestamp</th>
                  {isAdmin && <th className="px-4 py-3 text-right">Approval</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {transactions.map((tx) => (
                  <tr key={tx.id}>
                    <td className="px-4 py-3 font-mono font-bold">{tx.transaction_number}</td>
                    <td className="px-4 py-3">
                      <span className="font-mono font-semibold text-[#0066B3]">{tx.sku}</span>
                      <span className="block text-slate-500">{tx.part_name}</span>
                    </td>
                    <td className="px-4 py-3 font-bold">{tx.transaction_type}</td>
                    <td className="px-4 py-3 font-mono">
                      {tx.quantity} ({tx.quantity_before} &rarr; {tx.quantity_after})
                    </td>
                    <td className="px-4 py-3 font-mono">{formatCurrencyINR(tx.total_cost)}</td>
                    <td className="px-4 py-3 font-semibold">{tx.approval_status}</td>
                    <td className="px-4 py-3 text-slate-500">
                      {tx.performed_by_name}
                      <span className="block text-[10px]">{formatDateTime(tx.created_at)}</span>
                    </td>
                    {isAdmin && (
                      <td className="px-4 py-3 text-right">
                        {tx.approval_status === "PENDING" ? (
                          <div className="inline-flex gap-1">
                            <Button size="sm" variant="secondary" onClick={() => handleTxnDecision(tx.id, "APPROVE")}>
                              <Check className="h-3.5 w-3.5" />
                            </Button>
                            <Button size="sm" variant="danger" onClick={() => handleTxnDecision(tx.id, "REJECT")}>
                              <X className="h-3.5 w-3.5" />
                            </Button>
                          </div>
                        ) : "—"}
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </Card>

      {/* Create Spare SKU Modal */}
      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Register New Spare Part SKU" maxWidth="max-w-xl">
        <form onSubmit={handleCreatePart} className="space-y-3">
          {createErr && <div className="rounded bg-red-50 p-2 text-xs text-red-700">{createErr}</div>}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-semibold">Spare Name *</label>
              <Input required value={pName} onChange={(e) => setPName(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Category *</label>
              <Select required value={pCatId} onChange={(e) => setPCatId(e.target.value)}>
                {categories.map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
              </Select>
            </div>
          </div>
          <div className="grid grid-cols-3 gap-3">
            <div>
              <label className="mb-1 block text-xs font-semibold">Manufacturer *</label>
              <Input required value={pMfg} onChange={(e) => setPMfg(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Part Number *</label>
              <Input required value={pNum} onChange={(e) => setPNum(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Unit (UOM)</label>
              <Input value={pUom} onChange={(e) => setPUom(e.target.value)} />
            </div>
          </div>
          <div className="grid grid-cols-4 gap-3">
            <div>
              <label className="mb-1 block text-xs font-semibold">Unit Cost (INR)</label>
              <Input type="number" min={0} step="0.01" value={pCost} onChange={(e) => setPCost(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Initial Qty</label>
              <Input type="number" min={0} value={pQty} onChange={(e) => setPQty(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Min Stock</label>
              <Input type="number" min={0} value={pMin} onChange={(e) => setPMin(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Reorder Qty</label>
              <Input type="number" min={0} value={pReord} onChange={(e) => setPReord(e.target.value)} />
            </div>
          </div>
          <div className="grid grid-cols-3 gap-3">
            <div>
              <label className="mb-1 block text-xs font-semibold">Shelf / Bin</label>
              <Input value={pBin} onChange={(e) => setPBin(e.target.value)} placeholder="Bin A-02" />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Compatible Cat Codes</label>
              <Input value={pCompatCats} onChange={(e) => setPCompatCats(e.target.value)} placeholder="SW, SRV" />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Compatible Models</label>
              <Input value={pCompatMods} onChange={(e) => setPCompatMods(e.target.value)} placeholder="Catalyst 9200L" />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setCreateOpen(false)}>Cancel</Button>
            <Button type="submit">Register Spare Part</Button>
          </div>
        </form>
      </Modal>

      {/* Stock Operation Modal */}
      <Modal open={!!opPart} onClose={() => setOpPart(null)} title={opPart ? `Stock Operation — ${opPart.sku} (${opPart.name})` : ""}>
        {opPart && (
          <form onSubmit={handleStockOp} className="space-y-3">
            {opErr && <div className="rounded bg-red-50 p-2 text-xs text-red-700">{opErr}</div>}
            <div className="rounded bg-slate-50 p-2.5 text-xs dark:bg-slate-950">
              On Hand: <strong>{opPart.quantity_on_hand}</strong> • Reserved: <strong>{opPart.reserved_quantity}</strong> • Available: <strong>{opPart.available_quantity}</strong>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-1 block text-xs font-semibold">Operation Type *</label>
                <Select value={opType} onChange={(e) => setOpType(e.target.value)}>
                  {canManage && <option value="STOCK_IN">Stock In (Receive)</option>}
                  <option value="ISSUE">Issue for Repair</option>
                  <option value="RETURN">Return Unused to Store</option>
                  <option value="RESERVE">Reserve / Allocate</option>
                  <option value="RELEASE_RESERVATION">Release Reservation</option>
                  {canManage && <option value="STOCK_OUT">Stock Out</option>}
                  {canManage && <option value="ADJUSTMENT">Inventory Adjustment (+/-)</option>}
                  {canManage && <option value="TRANSFER">Transfer Store</option>}
                  {canManage && <option value="SCRAP">Scrap / Obsolete</option>}
                </Select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold">Quantity *</label>
                <Input type="number" required value={opQty} onChange={(e) => setOpQty(e.target.value)} />
              </div>
            </div>
            {opType === "TRANSFER" && (
              <div>
                <label className="mb-1 block text-xs font-semibold">Destination Store / Location</label>
                <Select value={opToLocId} onChange={(e) => setOpToLocId(e.target.value)}>
                  <option value="">Select location...</option>
                  {locations.map((l) => (
                    <option key={l.id} value={l.id}>{l.name}</option>
                  ))}
                </Select>
              </div>
            )}
            <div>
              <label className="mb-1 block text-xs font-semibold">Reference / PO / Ticket #</label>
              <Input value={opRef} onChange={(e) => setOpRef(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Remarks *</label>
              <Textarea required rows={2} value={opRemarks} onChange={(e) => setOpRemarks(e.target.value)} />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="outline" onClick={() => setOpPart(null)}>Cancel</Button>
              <Button type="submit">Confirm Stock Transaction</Button>
            </div>
          </form>
        )}
      </Modal>
    </div>
  );
}
