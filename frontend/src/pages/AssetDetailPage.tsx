import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowLeftRight,
  CalendarClock,
  ClipboardCheck,
  Clock,
  Edit3,
  ExternalLink,
  FileText,
  GitBranch,
  History,
  MapPin,
  Paperclip,
  Plus,
  Printer,
  QrCode,
  RefreshCcwDot,
  ShieldCheck,
  Trash2,
  UserCheck,
  Wrench,
} from "lucide-react";
import { api, downloadAuthorizedFile, getApiErrorMessage, resolveBackendUrl } from "@/api/client";
import { QRLabelModal } from "@/components/QRLabelModal";
import {
  AssetStatusBadge,
  LifecycleStageBadge,
  PriorityBadge,
  TicketStatusBadge,
  WarrantyBadge,
} from "@/components/StatusBadge";
import { Button, Card, Input, Modal, PageHeader, Select, Textarea } from "@/components/ui";
import { useAuth } from "@/context/AuthContext";
import { cn, formatCurrencyINR, formatDate, formatDateTime } from "@/lib/utils";
import type {
  Asset,
  AssetJourneyEvent,
  AssetMovement,
  LifecycleEvent,
  Location,
  MaintenanceTicket,
  ReplacementAnalysisItem,
  ServiceEvent,
  StatusHistoryItem,
  Vendor,
} from "@/types";

interface AssetDetailResponse {
  asset: Asset;
  status_history: StatusHistoryItem[];
  tickets: MaintenanceTicket[];
  movements: AssetMovement[];
  service_history: ServiceEvent[];
  lifecycle_events: LifecycleEvent[];
  replacement_analysis?: ReplacementAnalysisItem;
  attachments: { id: number; entity_type: string; file_name: string; url: string; created_at: string }[];
  journey: AssetJourneyEvent[];
}

function parseLabeledParts(raw?: string | null): { key?: string; value: string }[] {
  if (!raw) return [];
  return raw
    .split("|")
    .map((s) => s.trim())
    .filter(Boolean)
    .map((part) => {
      const idx = part.indexOf(":");
      if (idx > 0 && idx < 24) {
        return { key: part.slice(0, idx).trim(), value: part.slice(idx + 1).trim() };
      }
      return { value: part };
    });
}

const SERVICE_TYPES = [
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

const LIFECYCLE_STAGES = [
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

export function AssetDetailPage() {
  const { assetId } = useParams<{ assetId: string }>();
  const navigate = useNavigate();
  const { hasRole } = useAuth();
  const canEdit = hasRole("ADMIN", "STORE_KEEPER");
  const canChangeStatus = hasRole("ADMIN", "TECHNICIAN", "STORE_KEEPER");
  const canService = hasRole("ADMIN", "TECHNICIAN", "STORE_KEEPER");
  const canDelete = hasRole("ADMIN");

  const [detail, setDetail] = useState<AssetDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [activeTab, setActiveTab] = useState<"journey" | "service" | "lifecycle" | "maintenance" | "movements" | "status">("journey");
  const [qrOpen, setQrOpen] = useState(false);
  const [deleteModalOpen, setDeleteModalOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteErr, setDeleteErr] = useState("");
  const [notice, setNotice] = useState("");

  // Status Modal
  const [statusModalOpen, setStatusModalOpen] = useState(false);
  const [newStatus, setNewStatus] = useState("WORKING");
  const [statusRemarks, setStatusRemarks] = useState("");
  const [assignedName, setAssignedName] = useState("");
  const [statusErr, setStatusErr] = useState("");

  // Edit Metadata Modal
  const [editModalOpen, setEditModalOpen] = useState(false);
  const [editName, setEditName] = useState("");
  const [editAssigned, setEditAssigned] = useState("");
  const [editWarrantyEnd, setEditWarrantyEnd] = useState("");
  const [editRemarks, setEditRemarks] = useState("");

  // Warranty Modal
  const [warrantyModalOpen, setWarrantyModalOpen] = useState(false);
  const [wStart, setWStart] = useState("");
  const [wEnd, setWEnd] = useState("");
  const [wProvider, setWProvider] = useState("");
  const [wType, setWType] = useState("OEM_ONSITE");
  const [wCoverage, setWCoverage] = useState("");
  const [wContact, setWContact] = useState("");
  const [wClaim, setWClaim] = useState("");
  const [wTerms, setWTerms] = useState("");
  const [wFile, setWFile] = useState<File | null>(null);

  // Service Event Create/Edit Modal
  const [serviceModalOpen, setServiceModalOpen] = useState(false);
  const [editingService, setEditingService] = useState<ServiceEvent | null>(null);
  const [vendors, setVendors] = useState<Vendor[]>([]);
  const [srvType, setSrvType] = useState("INSPECTION");
  const [srvTitle, setSrvTitle] = useState("");
  const [srvDesc, setSrvDesc] = useState("");
  const [srvFindings, setSrvFindings] = useState("");
  const [srvActions, setSrvActions] = useState("");
  const [srvNextDate, setSrvNextDate] = useState("");
  const [srvResult, setSrvResult] = useState("COMPLETED");
  const [srvVendorId, setSrvVendorId] = useState("");
  const [srvProvider, setSrvProvider] = useState("");
  const [srvLaborCost, setSrvLaborCost] = useState("0");
  const [srvPartsCost, setSrvPartsCost] = useState("0");
  const [srvDowntime, setSrvDowntime] = useState("0");
  const [srvClaimNo, setSrvClaimNo] = useState("");
  const [srvFile, setSrvFile] = useState<File | null>(null);
  const [srvErr, setSrvErr] = useState("");

  // Lifecycle Transition Modal
  const [lcModalOpen, setLcModalOpen] = useState(false);
  const [lcTargetStage, setLcTargetStage] = useState("WORKING");
  const [lcRemarks, setLcRemarks] = useState("");
  const [lcRef, setLcRef] = useState("");
  const [lcDispMethod, setLcDispMethod] = useState("CERTIFIED_EWASTE_RECYCLER");
  const [lcDispVendor, setLcDispVendor] = useState("");
  const [lcErr, setLcErr] = useState("");

  // Disposal checklist state
  const [checklist, setChecklist] = useState<Record<string, boolean>>({});

  // Report Fault Modal
  const [faultModalOpen, setFaultModalOpen] = useState(false);
  const [faultCategory, setFaultCategory] = useState("Hardware Failure");
  const [faultPriority, setFaultPriority] = useState("HIGH");
  const [faultDesc, setFaultDesc] = useState("");
  const [faultErr, setFaultErr] = useState("");

  // Transfer Modal
  const [transferModalOpen, setTransferModalOpen] = useState(false);
  const [locations, setLocations] = useState<Location[]>([]);
  const [toLocId, setToLocId] = useState("");
  const [transferIssuedTo, setTransferIssuedTo] = useState("");
  const [transferReason, setTransferReason] = useState("");
  const [transferErr, setTransferErr] = useState("");

  const fetchDetail = useCallback(async () => {
    if (!assetId) return;
    setLoading(true);
    setError("");
    try {
      const res = await api.get<AssetDetailResponse>(`/assets/${encodeURIComponent(assetId)}/detail`);
      setDetail(res.data);
      const a = res.data.asset;
      setNewStatus(a.status);
      setAssignedName(a.assigned_to_name || "");
      setEditName(a.name);
      setEditAssigned(a.assigned_to_name || "");
      setEditWarrantyEnd(a.warranty_end || "");
      setEditRemarks(a.remarks || "");
      setWStart(a.warranty_start || "");
      setWEnd(a.warranty_end || "");
      setWProvider(a.warranty_provider || a.vendor?.name || "");
      setWType(a.warranty_type || "OEM_ONSITE");
      setWCoverage(a.warranty_coverage || "");
      setWContact(a.warranty_contact || "");
      setWClaim(a.warranty_claim_number || "");
      setWTerms(a.warranty_terms || "");
      setChecklist(
        a.disposal_checklist && Object.keys(a.disposal_checklist).length > 0
          ? a.disposal_checklist
          : {
              data_sanitization_wipe: false,
              storage_media_destroyed: false,
              accessories_recovered: false,
              qr_tag_decommissioned: false,
              ewaste_vendor_verified: false,
              finance_writeoff_cleared: false,
            }
      );
    } catch (err) {
      setError(getApiErrorMessage(err, "Asset could not be loaded"));
    } finally {
      setLoading(false);
    }
  }, [assetId]);

  useEffect(() => {
    fetchDetail();
  }, [fetchDetail]);

  useEffect(() => {
    if (transferModalOpen && locations.length === 0) {
      api.get<Location[]>("/locations").then((r) => setLocations(r.data));
    }
  }, [transferModalOpen, locations.length]);

  useEffect(() => {
    if (serviceModalOpen && vendors.length === 0) {
      api.get<Vendor[]>("/master/vendors").then((r) => setVendors(r.data));
    }
  }, [serviceModalOpen, vendors.length]);

  const handleStatusSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detail) return;
    setStatusErr("");
    try {
      await api.post(`/assets/${detail.asset.asset_id}/status`, {
        new_status: newStatus,
        remarks: statusRemarks,
        assigned_to_name: assignedName,
      });
      setStatusModalOpen(false);
      setStatusRemarks("");
      fetchDetail();
    } catch (err) {
      setStatusErr(getApiErrorMessage(err, "Could not update status"));
    }
  };

  const handleEditSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detail) return;
    await api.put(`/assets/${detail.asset.asset_id}`, {
      name: editName,
      assigned_to_name: editAssigned,
      warranty_end: editWarrantyEnd || null,
      remarks: editRemarks,
    });
    setEditModalOpen(false);
    fetchDetail();
  };

  const handleWarrantySubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detail) return;
    await api.put(`/assets/${detail.asset.asset_id}/warranty`, {
      warranty_start: wStart || null,
      warranty_end: wEnd || null,
      warranty_provider: wProvider || null,
      warranty_type: wType || null,
      warranty_coverage: wCoverage || null,
      warranty_contact: wContact || null,
      warranty_claim_number: wClaim || null,
      warranty_terms: wTerms || null,
    });
    if (wFile) {
      const fd = new FormData();
      fd.append("contract", wFile);
      await api.post(`/assets/${detail.asset.asset_id}/warranty-contract`, fd);
      setWFile(null);
    }
    setWarrantyModalOpen(false);
    setNotice("Warranty details saved.");
    fetchDetail();
  };

  const openCreateService = () => {
    setEditingService(null);
    setSrvType("INSPECTION");
    setSrvTitle("");
    setSrvDesc("");
    setSrvFindings("");
    setSrvActions("");
    setSrvNextDate("");
    setSrvResult("COMPLETED");
    setSrvVendorId("");
    setSrvProvider("");
    setSrvLaborCost("0");
    setSrvPartsCost("0");
    setSrvDowntime("0");
    setSrvClaimNo("");
    setSrvFile(null);
    setSrvErr("");
    setServiceModalOpen(true);
  };

  const openEditService = (ev: ServiceEvent) => {
    setEditingService(ev);
    setSrvType(ev.event_type);
    setSrvTitle(ev.title);
    setSrvDesc(ev.description || "");
    setSrvFindings(ev.findings || "");
    setSrvActions(ev.actions_performed || "");
    setSrvNextDate(ev.next_service_date || "");
    setSrvResult(ev.work_result);
    setSrvVendorId(ev.vendor_id ? String(ev.vendor_id) : "");
    setSrvProvider(ev.service_provider || "");
    setSrvLaborCost(String(ev.labor_cost || 0));
    setSrvPartsCost(String(ev.parts_cost || 0));
    setSrvDowntime(String(ev.downtime_minutes || 0));
    setSrvClaimNo(ev.warranty_claim_number || "");
    setSrvFile(null);
    setSrvErr("");
    setServiceModalOpen(true);
  };

  const handleServiceSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detail) return;
    setSrvErr("");
    try {
      let targetId: number;
      if (editingService) {
        const res = await api.put<ServiceEvent>(`/service-history/${editingService.id}`, {
          event_type: srvType,
          title: srvTitle,
          description: srvDesc || null,
          findings: srvFindings || null,
          actions_performed: srvActions || null,
          next_service_date: srvNextDate || null,
          work_result: srvResult,
          vendor_id: srvVendorId ? Number(srvVendorId) : null,
          service_provider: srvProvider || null,
          labor_cost: Number(srvLaborCost || 0),
          parts_cost: Number(srvPartsCost || 0),
          downtime_minutes: Number(srvDowntime || 0),
          warranty_claim_number: srvClaimNo || null,
        });
        targetId = res.data.id;
      } else {
        const res = await api.post<ServiceEvent>("/service-history", {
          asset_code_or_id: detail.asset.asset_id,
          event_type: srvType,
          title: srvTitle,
          description: srvDesc || null,
          findings: srvFindings || null,
          actions_performed: srvActions || null,
          next_service_date: srvNextDate || null,
          work_result: srvResult,
          vendor_id: srvVendorId ? Number(srvVendorId) : null,
          service_provider: srvProvider || null,
          labor_cost: Number(srvLaborCost || 0),
          parts_cost: Number(srvPartsCost || 0),
          downtime_minutes: Number(srvDowntime || 0),
          warranty_claim_number: srvClaimNo || null,
        });
        targetId = res.data.id;
      }
      if (srvFile) {
        const fd = new FormData();
        fd.append("file", srvFile);
        await api.post(`/service-history/${targetId}/attachments`, fd);
      }
      setServiceModalOpen(false);
      setNotice("Service history event saved.");
      fetchDetail();
    } catch (err) {
      setSrvErr(getApiErrorMessage(err, "Failed to save service event"));
    }
  };

  const handleLifecycleTransition = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detail) return;
    setLcErr("");
    try {
      const res = await api.post(`/lifecycle/assets/${detail.asset.asset_id}/transition`, {
        new_stage: lcTargetStage,
        remarks: lcRemarks,
        reference_number: lcRef || null,
        disposal_method: lcTargetStage === "DISPOSED" ? lcDispMethod : null,
        disposal_vendor: lcTargetStage === "DISPOSED" ? lcDispVendor || null : null,
        final_disposition_ref: lcTargetStage === "DISPOSED" ? lcRef || null : null,
        disposal_checklist: lcTargetStage === "DISPOSED" ? checklist : undefined,
      });
      setLcModalOpen(false);
      setLcRemarks("");
      setLcRef("");
      setNotice(res.data.message || "Lifecycle updated.");
      fetchDetail();
    } catch (err) {
      setLcErr(getApiErrorMessage(err, "Lifecycle transition failed"));
    }
  };

  const handleSaveChecklist = async () => {
    if (!detail) return;
    await api.put(`/lifecycle/assets/${detail.asset.asset_id}/disposal-checklist`, {
      disposal_checklist: checklist,
    });
    setNotice("Disposal checklist saved.");
    fetchDetail();
  };

  const handleReportFault = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detail) return;
    setFaultErr("");
    try {
      await api.post("/tickets", {
        asset_code_or_id: detail.asset.asset_id,
        fault_category: faultCategory,
        priority: faultPriority,
        description: faultDesc,
      });
      setFaultModalOpen(false);
      setFaultDesc("");
      fetchDetail();
    } catch (err) {
      setFaultErr(getApiErrorMessage(err, "Failed to report fault"));
    }
  };

  const handleTransfer = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detail) return;
    setTransferErr("");
    try {
      await api.post("/movements", {
        asset_code_or_id: detail.asset.asset_id,
        to_location_id: Number(toLocId),
        issued_to: transferIssuedTo || null,
        reason: transferReason,
      });
      setTransferModalOpen(false);
      setTransferReason("");
      fetchDetail();
    } catch (err) {
      setTransferErr(getApiErrorMessage(err, "Transfer failed"));
    }
  };

  if (loading) {
    return <div className="p-12 text-center text-sm text-slate-500">Loading asset details...</div>;
  }

  if (error || !detail) {
    return (
      <Card className="mx-auto max-w-lg p-8 text-center">
        <p className="text-base font-semibold text-red-600">{error || "Asset not found"}</p>
        <Button className="mt-4" variant="outline" onClick={() => navigate("/assets")}>
          Back to All Assets
        </Button>
      </Card>
    );
  }

  const a = detail.asset;
  const specItems = parseLabeledParts(a.description);
  const remarkItems = parseLabeledParts(a.remarks);
  const repl = detail.replacement_analysis;
  const isTerminal = a.lifecycle_stage === "DISPOSED" || a.lifecycle_stage === "LOST";
  const overdueService = detail.service_history.some((s) => s.is_next_service_overdue);
  const nextScheduled = detail.service_history
    .map((s) => s.next_service_date)
    .filter((d): d is string => !!d)
    .sort()[0];

  return (
    <div className="space-y-5">
      <div className="flex items-center gap-2 text-xs text-slate-500">
        <Link to="/assets" className="inline-flex items-center gap-1 hover:text-[#0066B3]">
          <ArrowLeft className="h-3.5 w-3.5" /> All Assets
        </Link>
        <span>/</span>
        <span className="font-mono font-semibold text-slate-700 dark:text-slate-300">{a.asset_id}</span>
      </div>

      <PageHeader
        title={`${a.asset_id} — ${a.name}`}
        subtitle={`${a.manufacturer} ${a.model} • Serial: ${a.serial_number}`}
        actions={
          <>
            <Button variant="outline" size="sm" onClick={() => setQrOpen(true)}>
              <Printer className="h-3.5 w-3.5" /> Print QR
            </Button>
            {canService && !isTerminal && (
              <Button variant="secondary" size="sm" onClick={openCreateService}>
                <Plus className="h-3.5 w-3.5" /> Log Service Event
              </Button>
            )}
            {canChangeStatus && a.status !== "RETIRED" && !isTerminal && (
              <Button variant="danger" size="sm" onClick={() => setFaultModalOpen(true)}>
                <AlertTriangle className="h-3.5 w-3.5" /> Report Issue
              </Button>
            )}
            {canEdit && a.status !== "RETIRED" && !isTerminal && (
              <Button variant="outline" size="sm" onClick={() => setTransferModalOpen(true)}>
                <ArrowLeftRight className="h-3.5 w-3.5" /> Move
              </Button>
            )}
            {canChangeStatus && a.status !== "RETIRED" && !isTerminal && (
              <Button size="sm" onClick={() => setStatusModalOpen(true)}>
                Change Status
              </Button>
            )}
            {canEdit && (
              <Button variant="outline" size="sm" onClick={() => setEditModalOpen(true)}>
                <Edit3 className="h-3.5 w-3.5" /> Edit
              </Button>
            )}
            {canDelete && !a.is_archived && (
              <Button
                variant="outline"
                size="sm"
                className="border-red-200 text-red-600 hover:bg-red-50 hover:text-red-700 dark:border-red-900 dark:text-red-400 dark:hover:bg-red-950/40"
                onClick={() => {
                  setDeleteErr("");
                  setDeleteModalOpen(true);
                }}
              >
                <Trash2 className="h-3.5 w-3.5" /> Delete Asset
              </Button>
            )}
          </>
        }
      />

      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-200">
          {notice}
        </div>
      )}

      {a.is_archived && (
        <div className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs font-medium text-amber-900 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
          This asset has been deleted/archived from active CMRL registers. Historical audit and maintenance records remain preserved.
        </div>
      )}

      {/* Top Dossier Cards */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        {/* Device & Assignment Details */}
        <Card className="p-5 lg:col-span-2">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3 dark:border-slate-800">
            <h2 className="text-sm font-bold uppercase tracking-wider text-slate-500">Asset Specifications &amp; Status</h2>
            <div className="flex flex-wrap items-center gap-2">
              <AssetStatusBadge status={a.status} />
              <LifecycleStageBadge stage={a.lifecycle_stage} />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-4 text-sm sm:grid-cols-3">
            <div>
              <p className="text-xs text-slate-400">Asset ID</p>
              <p className="font-mono font-bold text-[#0066B3] dark:text-sky-400">{a.asset_id}</p>
            </div>
            <div>
              <p className="text-xs text-slate-400">Category</p>
              <p className="font-semibold">{a.category.name}</p>
            </div>
            <div>
              <p className="text-xs text-slate-400">Serial Number</p>
              <p className="font-mono font-medium">{a.serial_number}</p>
            </div>
            <div>
              <p className="text-xs text-slate-400">Location</p>
              <p className="inline-flex items-center gap-1 font-semibold">
                <MapPin className="h-3.5 w-3.5 text-[#009E49]" /> {a.location.name}
              </p>
            </div>
            <div>
              <p className="text-xs text-slate-400">Assigned To</p>
              <p className="inline-flex items-center gap-1 font-medium">
                <UserCheck className="h-3.5 w-3.5 text-slate-400" /> {a.assigned_to_name || "Unassigned"}
              </p>
            </div>
            <div>
              <p className="text-xs text-slate-400">Department</p>
              <p className="font-medium">{a.department?.name || "—"}</p>
            </div>
            <div>
              <p className="text-xs text-slate-400">Vendor</p>
              <p className="font-medium">{a.vendor?.name || "—"}</p>
            </div>
            <div>
              <p className="text-xs text-slate-400">Purchase Date / Cost</p>
              <p className="font-medium">
                {formatDate(a.purchase_date)} • {formatCurrencyINR(a.purchase_cost)}
              </p>
            </div>
            <div>
              <p className="text-xs text-slate-400">Next Scheduled Service</p>
              <p className={cn("inline-flex items-center gap-1 font-medium", overdueService && "text-red-600 font-bold")}>
                <CalendarClock className="h-3.5 w-3.5" />
                {nextScheduled ? formatDate(nextScheduled) : "None scheduled"}
                {overdueService && " (OVERDUE)"}
              </p>
            </div>
          </div>

          {specItems.length > 0 && (
            <div className="mt-5 border-t border-slate-100 pt-4 dark:border-slate-800">
              <p className="mb-2.5 text-xs font-semibold text-slate-500">Hardware &amp; Peripherals</p>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                {specItems.map((item, idx) => (
                  <div
                    key={idx}
                    className="rounded-lg border border-slate-200 bg-slate-50/70 px-3 py-2 dark:border-slate-800 dark:bg-slate-950"
                  >
                    {item.key && <p className="text-[11px] text-slate-400">{item.key}</p>}
                    <p className="text-xs font-semibold text-slate-800 dark:text-slate-200">{item.value}</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {remarkItems.length > 0 && (
            <div className="mt-4 flex flex-wrap gap-2">
              {remarkItems.map((item, idx) => (
                <span
                  key={idx}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-700 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-300"
                >
                  {item.key && <span className="text-slate-400">{item.key}:</span>}
                  <span className="font-medium">{item.value}</span>
                </span>
              ))}
            </div>
          )}

          {/* Attachments */}
          {(a.photo_url || a.invoice_url || a.warranty_contract_url || detail.attachments.length > 0) && (
            <div className="mt-4 flex flex-wrap gap-2 border-t border-slate-200 pt-3 dark:border-slate-800">
              {a.photo_url && (
                <a
                  href={resolveBackendUrl(a.photo_url)}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium hover:bg-slate-50 dark:border-slate-700"
                >
                  <ExternalLink className="h-3.5 w-3.5" /> View Asset Photo
                </a>
              )}
              {a.invoice_url && (
                <a
                  href={resolveBackendUrl(a.invoice_url)}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium hover:bg-slate-50 dark:border-slate-700"
                >
                  <FileText className="h-3.5 w-3.5" /> View Purchase Invoice
                </a>
              )}
              {a.warranty_contract_url && (
                <a
                  href={resolveBackendUrl(a.warranty_contract_url)}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium hover:bg-slate-50 dark:border-slate-700"
                >
                  <ShieldCheck className="h-3.5 w-3.5" /> Warranty Contract
                </a>
              )}
            </div>
          )}
        </Card>

        {/* QR Tag Card */}
        <Card className="flex flex-col items-center justify-between p-5 text-center">
          <div className="w-full">
            <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
              <span className="inline-flex items-center gap-1">
                <QrCode className="h-4 w-4 text-[#0066B3]" /> Asset QR Identity
              </span>
              <span className="font-mono text-[11px]">{a.category.code}</span>
            </div>
            <div className="my-4 flex justify-center">
              <img
                src={resolveBackendUrl(a.qr_image_url || `/api/assets/${a.asset_id}/qr`)}
                alt={`QR Code for ${a.asset_id}`}
                className="h-44 w-auto rounded-lg border border-slate-200 bg-white p-1"
              />
            </div>
            <p className="font-mono text-sm font-bold text-slate-900 dark:text-slate-100">{a.asset_id}</p>
            <p className="mt-0.5 text-[11px] text-slate-400">Permanent QR — never changes across transfers</p>
          </div>
          <Button variant="outline" size="sm" className="mt-4 w-full" onClick={() => setQrOpen(true)}>
            Open Printable Asset Tag
          </Button>
        </Card>
      </div>

      {/* Warranty Tracking & Replacement Analysis Summary Row */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <Card className="p-5">
          <div className="mb-3 flex items-center justify-between border-b border-slate-200 pb-2.5 dark:border-slate-800">
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-[#0066B3]" />
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
                Warranty Tracking
              </h3>
            </div>
            <div className="flex items-center gap-2">
              <WarrantyBadge state={a.warranty_state} daysRemaining={a.warranty_days_remaining} />
              {canEdit && (
                <Button size="sm" variant="ghost" onClick={() => setWarrantyModalOpen(true)}>
                  <Edit3 className="h-3.5 w-3.5" /> Edit
                </Button>
              )}
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3 text-xs">
            <div>
              <p className="text-slate-400">Provider / Vendor</p>
              <p className="font-semibold">{a.warranty_provider || a.vendor?.name || "—"}</p>
            </div>
            <div>
              <p className="text-slate-400">Warranty Period</p>
              <p className="font-semibold">{formatDate(a.warranty_start)} → {formatDate(a.warranty_end)}</p>
            </div>
            <div>
              <p className="text-slate-400">Warranty Type</p>
              <p className="font-medium">{a.warranty_type || "—"}</p>
            </div>
            <div>
              <p className="text-slate-400">Claim Reference</p>
              <p className="font-mono font-medium">{a.warranty_claim_number || "—"}</p>
            </div>
            <div className="col-span-2">
              <p className="text-slate-400">Coverage &amp; Contact</p>
              <p className="font-medium">
                {a.warranty_coverage || "Standard hardware coverage"} {a.warranty_contact ? `• ${a.warranty_contact}` : ""}
              </p>
            </div>
          </div>
        </Card>

        {repl && (
          <Card className="p-5">
            <div className="mb-3 flex items-center justify-between border-b border-slate-200 pb-2.5 dark:border-slate-800">
              <div className="flex items-center gap-2">
                <RefreshCcwDot className="h-4 w-4 text-[#009E49]" />
                <h3 className="text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
                  Replacement Cost Estimation
                </h3>
              </div>
              <Link to="/replacement" className="text-xs font-semibold text-[#0066B3] hover:underline">
                Full Analysis &rarr;
              </Link>
            </div>
            <div className="grid grid-cols-3 gap-3 text-xs">
              <div>
                <p className="text-slate-400">Est. Replacement Cost</p>
                <p className="font-bold text-slate-900 dark:text-slate-100">{formatCurrencyINR(repl.current_replacement_cost)}</p>
              </div>
              <div>
                <p className="text-slate-400">Accumulated Maint</p>
                <p className="font-bold text-amber-600">{formatCurrencyINR(repl.accumulated_maintenance_cost)}</p>
              </div>
              <div>
                <p className="text-slate-400">Repair / Repl Ratio</p>
                <p className="font-mono font-bold">{repl.repair_vs_replacement_ratio_pct}%</p>
              </div>
              <div>
                <p className="text-slate-400">Remaining Life</p>
                <p className="font-semibold">{repl.remaining_useful_life_years} yrs (of {repl.useful_life_years}y)</p>
              </div>
              <div>
                <p className="text-slate-400">Total Downtime</p>
                <p className="font-semibold">{repl.downtime_hours} hrs ({repl.repair_count} repairs)</p>
              </div>
              <div>
                <p className="text-slate-400">Recommendation</p>
                <span
                  className={cn(
                    "inline-flex rounded px-2 py-0.5 text-[11px] font-bold",
                    repl.priority === "CRITICAL"
                      ? "bg-red-100 text-red-700"
                      : repl.priority === "HIGH"
                        ? "bg-amber-100 text-amber-800"
                        : "bg-emerald-100 text-emerald-700"
                  )}
                >
                  {repl.recommendation.replace(/_/g, " ")} ({repl.priority})
                </span>
              </div>
            </div>
          </Card>
        )}
      </div>

      {/* Tabs */}
      <Card className="overflow-hidden">
        <div className="flex flex-wrap border-b border-slate-200 bg-slate-50 px-4 dark:border-slate-800 dark:bg-slate-950">
          {(
            [
              { id: "journey", label: `Asset Journey (${detail.journey.length})`, icon: Clock },
              { id: "service", label: `Service History (${detail.service_history.length})`, icon: ClipboardCheck },
              { id: "lifecycle", label: `Lifecycle & Disposal (${detail.lifecycle_events.length})`, icon: GitBranch },
              { id: "maintenance", label: `Fault Tickets (${detail.tickets.length})`, icon: Wrench },
              { id: "movements", label: `Movements (${detail.movements.length})`, icon: ArrowLeftRight },
              { id: "status", label: `Status History (${detail.status_history.length})`, icon: History },
            ] as const
          ).map((t) => {
            const Icon = t.icon;
            return (
              <button
                key={t.id}
                onClick={() => setActiveTab(t.id)}
                className={cn(
                  "inline-flex items-center gap-2 border-b-2 px-4 py-3 text-xs font-semibold transition-colors",
                  activeTab === t.id
                    ? "border-[#0066B3] text-[#0066B3] dark:text-sky-400"
                    : "border-transparent text-slate-500 hover:text-slate-900 dark:hover:text-slate-200"
                )}
              >
                <Icon className="h-3.5 w-3.5" />
                {t.label}
              </button>
            );
          })}
        </div>

        <div className="p-5">
          {activeTab === "journey" && (
            <div className="relative space-y-5 pl-6 before:absolute before:bottom-2 before:left-2.5 before:top-2 before:w-0.5 before:bg-slate-200 dark:before:bg-slate-800">
              {detail.journey.map((ev) => (
                <div key={ev.id} className="relative">
                  <span
                    className={cn(
                      "absolute -left-[21px] top-1 h-3.5 w-3.5 rounded-full border-2 border-white dark:border-slate-900",
                      ev.event_type === "TICKET"
                        ? "bg-red-500"
                        : ev.event_type === "MOVEMENT"
                          ? "bg-[#0066B3]"
                          : ev.event_type === "SERVICE"
                            ? "bg-amber-500"
                            : "bg-[#009E49]"
                    )}
                  />
                  <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-950">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="text-sm font-semibold text-slate-900 dark:text-slate-100">{ev.title}</p>
                      <span className="font-mono text-[11px] text-slate-400">{formatDateTime(ev.timestamp)}</span>
                    </div>
                    {ev.subtitle && <p className="mt-0.5 text-[11px] font-medium text-[#0066B3] dark:text-sky-400">{ev.subtitle}</p>}
                    {ev.remarks && <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">{ev.remarks}</p>}
                    <p className="mt-1.5 text-[11px] font-medium text-slate-500">
                      Recorded by: <span className="text-slate-700 dark:text-slate-300">{ev.actor_name}</span>
                    </p>
                  </div>
                </div>
              ))}
            </div>
          )}

          {activeTab === "service" && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-xs text-slate-500">
                  Chronological service, inspection, component replacement, calibration &amp; warranty claim log.
                </p>
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() =>
                      downloadAuthorizedFile(
                        `/api/service-history/export?format=pdf&asset=${encodeURIComponent(a.asset_id)}`,
                        `${a.asset_id}_service_history.pdf`
                      )
                    }
                  >
                    Export PDF
                  </Button>
                  {canService && !isTerminal && (
                    <Button size="sm" onClick={openCreateService}>
                      <Plus className="h-3.5 w-3.5" /> Add Service Event
                    </Button>
                  )}
                </div>
              </div>

              {detail.service_history.length === 0 ? (
                <p className="py-6 text-center text-sm text-slate-500">No service events recorded for this asset yet.</p>
              ) : (
                <div className="space-y-3">
                  {detail.service_history.map((se) => (
                    <div key={se.id} className="rounded-xl border border-slate-200 p-4 dark:border-slate-800">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div>
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-mono text-xs font-bold text-[#0066B3] dark:text-sky-400">
                              {se.service_number}
                            </span>
                            <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] font-bold uppercase text-slate-700 dark:bg-slate-800 dark:text-slate-200">
                              {se.event_type.replace(/_/g, " ")}
                            </span>
                            <span className="rounded bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300">
                              {se.work_result}
                            </span>
                            {se.ticket_number && (
                              <Link to="/maintenance" className="font-mono text-[11px] font-semibold text-amber-600 hover:underline">
                                Ticket: {se.ticket_number}
                              </Link>
                            )}
                            {se.is_next_service_overdue && (
                              <span className="rounded bg-red-600 px-2 py-0.5 text-[10px] font-bold text-white">
                                OVERDUE INSPECTION
                              </span>
                            )}
                          </div>
                          <h4 className="mt-1 text-sm font-bold text-slate-900 dark:text-slate-100">{se.title}</h4>
                        </div>
                        <div className="flex items-center gap-2 text-xs">
                          <span className="font-mono text-slate-400">{formatDateTime(se.event_timestamp)}</span>
                          {canService && (
                            <Button size="sm" variant="ghost" onClick={() => openEditService(se)}>
                              <Edit3 className="h-3.5 w-3.5" />
                            </Button>
                          )}
                        </div>
                      </div>

                      {se.description && <p className="mt-2 text-xs text-slate-600 dark:text-slate-300">{se.description}</p>}
                      {(se.findings || se.actions_performed) && (
                        <div className="mt-2 grid grid-cols-1 gap-2 rounded-lg bg-slate-50 p-2.5 text-xs dark:bg-slate-950 sm:grid-cols-2">
                          {se.findings && (
                            <div>
                              <span className="font-semibold text-slate-500">Findings: </span>
                              {se.findings}
                            </div>
                          )}
                          {se.actions_performed && (
                            <div>
                              <span className="font-semibold text-slate-500">Actions: </span>
                              {se.actions_performed}
                            </div>
                          )}
                        </div>
                      )}

                      <div className="mt-3 flex flex-wrap items-center gap-4 text-[11px] text-slate-500">
                        <span>
                          Tech/Provider: <strong>{se.technician_name || se.service_provider || se.vendor_name || "Internal"}</strong>
                        </span>
                        <span>
                          Labor: <strong>{formatCurrencyINR(se.labor_cost)}</strong> • Parts:{" "}
                          <strong>{formatCurrencyINR(se.parts_cost)}</strong> • Total:{" "}
                          <strong className="text-slate-900 dark:text-slate-100">{formatCurrencyINR(se.total_cost)}</strong>
                        </span>
                        <span>Downtime: <strong>{se.downtime_minutes} min</strong></span>
                        {se.next_service_date && (
                          <span>Next Service: <strong>{formatDate(se.next_service_date)}</strong></span>
                        )}
                      </div>

                      {se.attachments.length > 0 && (
                        <div className="mt-2 flex flex-wrap gap-2">
                          {se.attachments.map((att) => (
                            <a
                              key={att.id}
                              href={resolveBackendUrl(att.url)}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex items-center gap-1 rounded border border-slate-200 px-2 py-1 text-[11px] font-medium hover:bg-slate-50 dark:border-slate-700"
                            >
                              <Paperclip className="h-3 w-3" /> {att.file_name}
                            </a>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {activeTab === "lifecycle" && (
            <div className="space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-xs">
                  <span className="text-slate-500">Current Stage:</span>
                  <LifecycleStageBadge stage={a.lifecycle_stage} />
                  {a.purchase_order_ref && (
                    <span className="font-mono text-slate-500">• PO: {a.purchase_order_ref}</span>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() =>
                      downloadAuthorizedFile(
                        `/api/lifecycle/assets/${encodeURIComponent(a.asset_id)}/disposition-certificate?format=pdf`,
                        `${a.asset_id}_disposition_certificate.pdf`
                      )
                    }
                  >
                    <Printer className="h-3.5 w-3.5" /> Disposition Certificate PDF
                  </Button>
                  {canChangeStatus && !isTerminal && (
                    <Button
                      size="sm"
                      onClick={() => {
                        setLcTargetStage(a.lifecycle_stage || "IN_STORE");
                        setLcErr("");
                        setLcModalOpen(true);
                      }}
                    >
                      Transition Lifecycle Stage
                    </Button>
                  )}
                </div>
              </div>

              {/* Procurement & Disposal Summary */}
              <div className="grid grid-cols-2 gap-4 rounded-xl border border-slate-200 bg-slate-50/70 p-4 text-xs dark:border-slate-800 dark:bg-slate-950 sm:grid-cols-4">
                <div>
                  <p className="text-slate-400">Requisition / PO</p>
                  <p className="font-mono font-semibold">{a.requisition_number || "—"} / {a.purchase_order_ref || "—"}</p>
                </div>
                <div>
                  <p className="text-slate-400">Received &amp; Inspector</p>
                  <p className="font-medium">{formatDate(a.received_date)} ({a.receiving_inspector || "—"})</p>
                </div>
                <div>
                  <p className="text-slate-400">Commissioned / Deployed</p>
                  <p className="font-medium">{formatDate(a.commissioning_date)} / {formatDate(a.deployment_date)}</p>
                </div>
                <div>
                  <p className="text-slate-400">Retirement / Disposal</p>
                  <p className="font-medium">
                    {formatDate(a.retirement_date)} / {formatDate(a.disposal_date)}
                  </p>
                </div>
              </div>

              {/* Disposal Checklist */}
              <div className="rounded-xl border border-slate-200 p-4 dark:border-slate-800">
                <div className="mb-3 flex items-center justify-between">
                  <h4 className="text-xs font-bold uppercase tracking-wider text-slate-500">Decommissioning &amp; Disposal Checklist</h4>
                  {canChangeStatus && (
                    <Button size="sm" variant="outline" onClick={handleSaveChecklist}>
                      Save Checklist
                    </Button>
                  )}
                </div>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  {Object.entries(checklist).map(([key, val]) => (
                    <label key={key} className="flex items-center gap-2 rounded-lg border border-slate-100 p-2 text-xs dark:border-slate-800">
                      <input
                        type="checkbox"
                        disabled={!canChangeStatus}
                        checked={!!val}
                        onChange={(e) => setChecklist((prev) => ({ ...prev, [key]: e.target.checked }))}
                      />
                      <span className="capitalize">{key.replace(/_/g, " ")}</span>
                    </label>
                  ))}
                </div>
              </div>

              {/* Chain of Custody Events */}
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 text-slate-500 dark:border-slate-800">
                    <tr>
                      <th className="py-2 pr-4">Timestamp</th>
                      <th className="py-2 pr-4">Transition</th>
                      <th className="py-2 pr-4">Location / Custodian</th>
                      <th className="py-2 pr-4">Actor / Approver</th>
                      <th className="py-2 pr-4">Status</th>
                      <th className="py-2">Remarks</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {detail.lifecycle_events.map((ev) => (
                      <tr key={ev.id}>
                        <td className="py-2.5 pr-4 font-mono text-slate-500">{formatDateTime(ev.event_at)}</td>
                        <td className="py-2.5 pr-4 font-semibold">
                          {ev.previous_stage ? `${ev.previous_stage} → ` : ""}
                          {ev.new_stage}
                        </td>
                        <td className="py-2.5 pr-4">
                          {ev.location_name || "—"} {ev.custodian_name ? `(${ev.custodian_name})` : ""}
                        </td>
                        <td className="py-2.5 pr-4">
                          {ev.actor_name} {ev.approved_by_name ? `/ Approved: ${ev.approved_by_name}` : ""}
                        </td>
                        <td className="py-2.5 pr-4 font-semibold">{ev.approval_status}</td>
                        <td className="py-2.5">{ev.remarks || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {activeTab === "maintenance" && (
            <div className="space-y-3">
              {detail.tickets.length === 0 ? (
                <p className="text-sm text-slate-500">No fault or maintenance tickets logged for this asset.</p>
              ) : (
                detail.tickets.map((t) => (
                  <div key={t.id} className="rounded-lg border border-slate-200 p-4 dark:border-slate-800">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-sm font-bold text-[#0066B3]">{t.ticket_number}</span>
                        <span className="text-xs font-semibold">{t.fault_category}</span>
                      </div>
                      <div className="flex items-center gap-2">
                        <PriorityBadge priority={t.priority} />
                        <TicketStatusBadge status={t.status} />
                      </div>
                    </div>
                    <p className="mt-2 text-xs text-slate-600 dark:text-slate-300">{t.description}</p>
                    <p className="mt-2 text-[11px] text-slate-400">
                      Reported {formatDateTime(t.reported_at)} by {t.reported_by_name}
                      {t.assigned_to_name ? ` • Technician: ${t.assigned_to_name}` : ""}
                    </p>
                  </div>
                ))
              )}
            </div>
          )}

          {activeTab === "movements" && (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 text-slate-500 dark:border-slate-800">
                  <tr>
                    <th className="py-2 pr-4">Movement No</th>
                    <th className="py-2 pr-4">From</th>
                    <th className="py-2 pr-4">To</th>
                    <th className="py-2 pr-4">Issued To</th>
                    <th className="py-2 pr-4">Date</th>
                    <th className="py-2 pr-4">Status</th>
                    <th className="py-2">Reason</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {detail.movements.length === 0 ? (
                    <tr>
                      <td colSpan={7} className="py-6 text-center text-slate-500">
                        No location transfers recorded yet.
                      </td>
                    </tr>
                  ) : (
                    detail.movements.map((m) => (
                      <tr key={m.id}>
                        <td className="py-2.5 pr-4 font-mono font-bold text-[#0066B3]">{m.movement_number}</td>
                        <td className="py-2.5 pr-4">{m.from_location_name}</td>
                        <td className="py-2.5 pr-4 font-semibold">{m.to_location_name}</td>
                        <td className="py-2.5 pr-4">{m.issued_to || "—"}</td>
                        <td className="py-2.5 pr-4">{formatDate(m.transfer_date)}</td>
                        <td className="py-2.5 pr-4 font-semibold">{m.approval_status}</td>
                        <td className="py-2.5">{m.reason}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          )}

          {activeTab === "status" && (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-200 text-slate-500 dark:border-slate-800">
                  <tr>
                    <th className="py-2 pr-4">Timestamp</th>
                    <th className="py-2 pr-4">Previous Status</th>
                    <th className="py-2 pr-4">New Status</th>
                    <th className="py-2 pr-4">Changed By</th>
                    <th className="py-2">Remarks</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {detail.status_history.map((s) => (
                    <tr key={s.id}>
                      <td className="py-2.5 pr-4 font-mono text-slate-500">{formatDateTime(s.changed_at)}</td>
                      <td className="py-2.5 pr-4">{s.previous_status ? <AssetStatusBadge status={s.previous_status} /> : "—"}</td>
                      <td className="py-2.5 pr-4"><AssetStatusBadge status={s.new_status} /></td>
                      <td className="py-2.5 pr-4 font-medium">{s.changed_by_name}</td>
                      <td className="py-2.5 text-slate-600 dark:text-slate-300">{s.remarks || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </Card>

      {/* Modals */}
      <QRLabelModal asset={a} open={qrOpen} onClose={() => setQrOpen(false)} />

      {/* Warranty Edit Modal */}
      <Modal open={warrantyModalOpen} onClose={() => setWarrantyModalOpen(false)} title={`Warranty Management — ${a.asset_id}`}>
        <form onSubmit={handleWarrantySubmit} className="space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-semibold">Warranty Start</label>
              <Input type="date" value={wStart} onChange={(e) => setWStart(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Warranty End</label>
              <Input type="date" value={wEnd} onChange={(e) => setWEnd(e.target.value)} />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-semibold">Provider / Vendor</label>
              <Input value={wProvider} onChange={(e) => setWProvider(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Warranty Type</label>
              <Select value={wType} onChange={(e) => setWType(e.target.value)}>
                <option value="OEM_ONSITE">OEM Onsite</option>
                <option value="CARRY_IN">Carry-In</option>
                <option value="AMC">Annual Maintenance Contract (AMC)</option>
                <option value="EXTENDED">Extended Warranty</option>
              </Select>
            </div>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Coverage Scope</label>
            <Input value={wCoverage} onChange={(e) => setWCoverage(e.target.value)} />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-semibold">Support Contact</label>
              <Input value={wContact} onChange={(e) => setWContact(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Claim Reference</label>
              <Input value={wClaim} onChange={(e) => setWClaim(e.target.value)} />
            </div>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Warranty Terms</label>
            <Textarea rows={2} value={wTerms} onChange={(e) => setWTerms(e.target.value)} />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Contract Attachment (PDF/Image)</label>
            <input type="file" accept=".pdf,.png,.jpg,.jpeg" onChange={(e) => setWFile(e.target.files?.[0] || null)} className="text-xs" />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setWarrantyModalOpen(false)}>Cancel</Button>
            <Button type="submit">Save Warranty</Button>
          </div>
        </form>
      </Modal>

      {/* Service Event Create / Edit Modal */}
      <Modal
        open={serviceModalOpen}
        onClose={() => setServiceModalOpen(false)}
        title={editingService ? `Edit Service Event — ${editingService.service_number}` : `Log Service Event — ${a.asset_id}`}
        maxWidth="max-w-2xl"
      >
        <form onSubmit={handleServiceSubmit} className="space-y-3">
          {srvErr && <div className="rounded bg-red-50 p-2 text-xs text-red-700">{srvErr}</div>}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-semibold">Event Type *</label>
              <Select value={srvType} onChange={(e) => setSrvType(e.target.value)}>
                {SERVICE_TYPES.map((st) => (
                  <option key={st} value={st}>{st.replace(/_/g, " ")}</option>
                ))}
              </Select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Work Result *</label>
              <Select value={srvResult} onChange={(e) => setSrvResult(e.target.value)}>
                <option value="COMPLETED">Completed</option>
                <option value="PARTIAL">Partial</option>
                <option value="PENDING">Pending</option>
                <option value="FAILED">Failed</option>
                <option value="DEFERRED">Deferred</option>
              </Select>
            </div>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Summary / Title *</label>
            <Input required value={srvTitle} onChange={(e) => setSrvTitle(e.target.value)} placeholder="e.g. Quarterly preventive inspection & firmware check" />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Description</label>
            <Textarea rows={2} value={srvDesc} onChange={(e) => setSrvDesc(e.target.value)} />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-semibold">Findings</label>
              <Textarea rows={2} value={srvFindings} onChange={(e) => setSrvFindings(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Actions Performed</label>
              <Textarea rows={2} value={srvActions} onChange={(e) => setSrvActions(e.target.value)} />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div>
              <label className="mb-1 block text-xs font-semibold">Labor Cost (INR)</label>
              <Input type="number" min={0} step="0.01" value={srvLaborCost} onChange={(e) => setSrvLaborCost(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Parts Cost (INR)</label>
              <Input type="number" min={0} step="0.01" value={srvPartsCost} onChange={(e) => setSrvPartsCost(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Downtime (min)</label>
              <Input type="number" min={0} value={srvDowntime} onChange={(e) => setSrvDowntime(e.target.value)} />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Next Service Date</label>
              <Input type="date" value={srvNextDate} onChange={(e) => setSrvNextDate(e.target.value)} />
            </div>
          </div>
          <div className="grid grid-cols-3 gap-3">
            <div>
              <label className="mb-1 block text-xs font-semibold">Vendor</label>
              <Select value={srvVendorId} onChange={(e) => setSrvVendorId(e.target.value)}>
                <option value="">Internal IT</option>
                {vendors.map((v) => (
                  <option key={v.id} value={v.id}>{v.name}</option>
                ))}
              </Select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Service Provider</label>
              <Input value={srvProvider} onChange={(e) => setSrvProvider(e.target.value)} placeholder="External engineer/team" />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Warranty Claim #</label>
              <Input value={srvClaimNo} onChange={(e) => setSrvClaimNo(e.target.value)} />
            </div>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Attach Service Report / Photo</label>
            <input type="file" accept=".pdf,.png,.jpg,.jpeg,.webp,.txt" onChange={(e) => setSrvFile(e.target.files?.[0] || null)} className="text-xs" />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="outline" onClick={() => setServiceModalOpen(false)}>Cancel</Button>
            <Button type="submit">{editingService ? "Save Changes" : "Create Service Record"}</Button>
          </div>
        </form>
      </Modal>

      {/* Lifecycle Transition Modal */}
      <Modal open={lcModalOpen} onClose={() => setLcModalOpen(false)} title={`Transition Lifecycle Stage — ${a.asset_id}`}>
        <form onSubmit={handleLifecycleTransition} className="space-y-3">
          {lcErr && <div className="rounded bg-red-50 p-2 text-xs text-red-700">{lcErr}</div>}
          <div>
            <label className="mb-1 block text-xs font-semibold">Target Lifecycle Stage *</label>
            <Select value={lcTargetStage} onChange={(e) => setLcTargetStage(e.target.value)}>
              {LIFECYCLE_STAGES.map((st) => (
                <option key={st} value={st}>{st.replace(/_/g, " ")}</option>
              ))}
            </Select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">PO / Disposition Reference</label>
            <Input value={lcRef} onChange={(e) => setLcRef(e.target.value)} placeholder="PO #, RMA #, or E-Waste Certificate #" />
          </div>
          {lcTargetStage === "DISPOSED" && (
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-1 block text-xs font-semibold">Disposal Method</label>
                <Input value={lcDispMethod} onChange={(e) => setLcDispMethod(e.target.value)} />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold">Disposal Vendor / Buyer</label>
                <Input value={lcDispVendor} onChange={(e) => setLcDispVendor(e.target.value)} />
              </div>
            </div>
          )}
          {(lcTargetStage === "RETIRED" || lcTargetStage === "DISPOSED" || lcTargetStage === "LOST") && (
            <div className="rounded border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-200">
              Terminal lifecycle action: non-Admin requests are routed for Admin approval, and DISPOSED/LOST assets cannot be returned to active store.
            </div>
          )}
          <div>
            <label className="mb-1 block text-xs font-semibold">Remarks / Reason *</label>
            <Textarea required rows={3} value={lcRemarks} onChange={(e) => setLcRemarks(e.target.value)} />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setLcModalOpen(false)}>Cancel</Button>
            <Button type="submit">Confirm Transition</Button>
          </div>
        </form>
      </Modal>

      <Modal open={statusModalOpen} onClose={() => setStatusModalOpen(false)} title={`Update Status — ${a.asset_id}`}>
        <form onSubmit={handleStatusSubmit} className="space-y-4">
          {statusErr && <div className="rounded bg-red-50 p-2.5 text-xs text-red-700">{statusErr}</div>}
          <div>
            <label className="mb-1 block text-xs font-semibold">New Lifecycle Status *</label>
            <Select value={newStatus} onChange={(e) => setNewStatus(e.target.value)}>
              <option value="WORKING">WORKING</option>
              <option value="NOT_WORKING">NOT WORKING</option>
              <option value="IN_STORE">IN STORE</option>
              <option value="UNDER_REPAIR">UNDER REPAIR</option>
              <option value="RETIRED">RETIRED (Terminal)</option>
            </Select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Assigned Employee / Custodian</label>
            <Input value={assignedName} onChange={(e) => setAssignedName(e.target.value)} />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Audit Remarks *</label>
            <Textarea required rows={3} value={statusRemarks} onChange={(e) => setStatusRemarks(e.target.value)} placeholder="Reason for status transition..." />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setStatusModalOpen(false)}>Cancel</Button>
            <Button type="submit">Save Status Change</Button>
          </div>
        </form>
      </Modal>

      <Modal open={editModalOpen} onClose={() => setEditModalOpen(false)} title={`Edit Asset Metadata — ${a.asset_id}`}>
        <form onSubmit={handleEditSubmit} className="space-y-4">
          <div>
            <label className="mb-1 block text-xs font-semibold">Asset Name</label>
            <Input required value={editName} onChange={(e) => setEditName(e.target.value)} />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Assigned Custodian</label>
            <Input value={editAssigned} onChange={(e) => setEditAssigned(e.target.value)} />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Warranty End Date</label>
            <Input type="date" value={editWarrantyEnd} onChange={(e) => setEditWarrantyEnd(e.target.value)} />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Remarks</label>
            <Textarea rows={2} value={editRemarks} onChange={(e) => setEditRemarks(e.target.value)} />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setEditModalOpen(false)}>Cancel</Button>
            <Button type="submit">Save Changes</Button>
          </div>
        </form>
      </Modal>

      <Modal open={faultModalOpen} onClose={() => setFaultModalOpen(false)} title={`Report Fault — ${a.asset_id}`}>
        <form onSubmit={handleReportFault} className="space-y-4">
          {faultErr && <div className="rounded bg-red-50 p-2.5 text-xs text-red-700">{faultErr}</div>}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-semibold">Fault Category</label>
              <Select value={faultCategory} onChange={(e) => setFaultCategory(e.target.value)}>
                <option value="Hardware Failure">Hardware Failure</option>
                <option value="Network Connectivity">Network Connectivity</option>
                <option value="Power / Battery">Power / Battery</option>
                <option value="Camera Offline">Camera Offline</option>
                <option value="Peripheral Fault">Peripheral Fault</option>
                <option value="OS / Software">OS / Software</option>
              </Select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold">Priority</label>
              <Select value={faultPriority} onChange={(e) => setFaultPriority(e.target.value)}>
                <option value="LOW">LOW</option>
                <option value="MEDIUM">MEDIUM</option>
                <option value="HIGH">HIGH</option>
                <option value="CRITICAL">CRITICAL</option>
              </Select>
            </div>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Fault Description *</label>
            <Textarea required rows={3} value={faultDesc} onChange={(e) => setFaultDesc(e.target.value)} placeholder="Describe symptoms and HQ zone impact..." />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setFaultModalOpen(false)}>Cancel</Button>
            <Button type="submit" variant="danger">Log Fault Ticket</Button>
          </div>
        </form>
      </Modal>

      <Modal open={transferModalOpen} onClose={() => setTransferModalOpen(false)} title={`Transfer Asset — ${a.asset_id}`}>
        <form onSubmit={handleTransfer} className="space-y-4">
          {transferErr && <div className="rounded bg-red-50 p-2.5 text-xs text-red-700">{transferErr}</div>}
          <p className="text-xs text-slate-500">
            Current Location: <strong>{a.location.name}</strong> (Permanent ID {a.asset_id} will not change)
          </p>
          <div>
            <label className="mb-1 block text-xs font-semibold">Destination Location *</label>
            <Select required value={toLocId} onChange={(e) => setToLocId(e.target.value)}>
              <option value="">Select destination...</option>
              {locations
                .filter((l) => l.id !== a.location.id)
                .map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.name} ({l.location_code})
                  </option>
                ))}
            </Select>
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Issued To (Employee / Desk)</label>
            <Input value={transferIssuedTo} onChange={(e) => setTransferIssuedTo(e.target.value)} placeholder="New custodian name" />
          </div>
          <div>
            <label className="mb-1 block text-xs font-semibold">Transfer Reason *</label>
            <Input required value={transferReason} onChange={(e) => setTransferReason(e.target.value)} placeholder="Operational reallocation, replacement..." />
          </div>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setTransferModalOpen(false)}>Cancel</Button>
            <Button type="submit">Execute Transfer</Button>
          </div>
        </form>
      </Modal>

      <Modal
        open={deleteModalOpen}
        onClose={() => !deleting && setDeleteModalOpen(false)}
        title={`Delete Asset — ${a.asset_id}`}
      >
        <div className="space-y-4">
          {deleteErr && (
            <div className="rounded-lg bg-red-50 p-2.5 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-300">
              {deleteErr}
            </div>
          )}
          <p className="text-sm text-slate-600 dark:text-slate-300">
            Are you sure you want to delete <strong>{a.name}</strong> (
            <span className="font-mono font-semibold">{a.asset_id}</span>)?
          </p>
          <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-300">
            This removes the asset from active CMRL registers, dashboards, and reports while preserving historical audit logs and maintenance records.
          </p>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" disabled={deleting} onClick={() => setDeleteModalOpen(false)}>
              Cancel
            </Button>
            <Button
              type="button"
              variant="danger"
              disabled={deleting}
              onClick={async () => {
                setDeleting(true);
                setDeleteErr("");
                try {
                  await api.delete(`/assets/${a.asset_id}`);
                  setDeleteModalOpen(false);
                  navigate("/assets");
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
