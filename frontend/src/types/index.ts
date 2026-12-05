export type RoleName = "ADMIN" | "TECHNICIAN" | "STORE_KEEPER" | "FINANCE" | "VIEWER";

export type AssetStatus = "WORKING" | "NOT_WORKING" | "IN_STORE" | "UNDER_REPAIR" | "RETIRED";

export type LifecycleStage =
  | "PLANNED"
  | "PROCUREMENT_REQUESTED"
  | "PROCURED"
  | "RECEIVED"
  | "IN_STORE"
  | "ASSIGNED"
  | "WORKING"
  | "UNDER_REPAIR"
  | "RETIRED"
  | "DISPOSED"
  | "LOST"
  | "DAMAGED";

export type WarrantyState = "ACTIVE" | "EXPIRING" | "EXPIRED" | "MISSING" | "RETIRED";

export type ServiceEventType =
  | "INSPECTION"
  | "PREVENTIVE_MAINTENANCE"
  | "REPAIR"
  | "COMPONENT_REPLACEMENT"
  | "WARRANTY_CLAIM"
  | "CLEANING"
  | "CALIBRATION"
  | "SOFTWARE_UPDATE"
  | "DISPOSAL"
  | "OTHER";

export type MetroLine = "BLUE" | "GREEN" | "INTERCHANGE" | "NONE";

export type LocationType = "METRO_STATION" | "DEPOT" | "CENTRAL_STORE" | "OFFICE" | "DATA_CENTRE" | "OTHER";

export interface RoleSummary {
  id: number;
  name: RoleName;
  description?: string | null;
}

export interface Department {
  id: number;
  code: string;
  name: string;
  description?: string | null;
  is_active?: boolean;
}

export interface Vendor {
  id: number;
  code: string;
  name: string;
  contact_person?: string | null;
  email?: string | null;
  phone?: string | null;
  address?: string | null;
  gst_number?: string | null;
  is_active?: boolean;
}

export interface Category {
  id: number;
  code: string;
  name: string;
  description?: string | null;
  low_stock_threshold: number;
  is_active: boolean;
}

export interface Location {
  id: number;
  location_code: string;
  name: string;
  location_type: LocationType;
  metro_line: MetroLine;
  map_x?: number | null;
  map_y?: number | null;
  sequence_order: number;
  address?: string | null;
  description?: string | null;
  is_active: boolean;
  asset_count: number;
  working_count: number;
  faulty_count: number;
  under_repair_count: number;
  in_store_count: number;
}

export interface User {
  id: number;
  employee_id: string;
  full_name: string;
  username: string;
  email: string;
  phone?: string | null;
  role: RoleSummary;
  department?: Department | null;
  location?: {
    id: number;
    location_code: string;
    name: string;
    location_type: string;
    metro_line: string;
  } | null;
  is_active: boolean;
  must_change_password?: boolean;
  mfa_enabled?: boolean;
  locked_until?: string | null;
  password_changed_at?: string | null;
  last_login_at?: string | null;
  created_at: string;
}

export interface Asset {
  id: number;
  asset_id: string;
  name: string;
  category: Category;
  manufacturer: string;
  model: string;
  serial_number: string;
  purchase_date?: string | null;
  purchase_cost?: string | number | null;
  warranty_start?: string | null;
  warranty_end?: string | null;
  warranty_provider?: string | null;
  warranty_type?: string | null;
  warranty_coverage?: string | null;
  warranty_contact?: string | null;
  warranty_claim_number?: string | null;
  warranty_terms?: string | null;
  warranty_contract_url?: string | null;
  warranty_state?: WarrantyState;
  warranty_days_remaining?: number | null;
  vendor?: Vendor | null;
  location: Location;
  department?: Department | null;
  assigned_to_name?: string | null;
  assigned_to_user_id?: number | null;
  status: AssetStatus;
  lifecycle_stage?: LifecycleStage;
  procurement_request_date?: string | null;
  purchase_order_ref?: string | null;
  requisition_number?: string | null;
  expected_delivery_date?: string | null;
  received_date?: string | null;
  receiving_inspector?: string | null;
  commissioning_date?: string | null;
  deployment_date?: string | null;
  retirement_date?: string | null;
  retirement_reason?: string | null;
  disposal_date?: string | null;
  disposal_method?: string | null;
  disposal_vendor?: string | null;
  disposal_cost_or_recovery?: string | number | null;
  final_disposition_ref?: string | null;
  disposal_checklist?: Record<string, boolean>;
  replaced_by_asset_id?: string | null;
  useful_life_years?: number | null;
  replacement_cost_override?: string | number | null;
  replacement_notes?: string | null;
  description?: string | null;
  remarks?: string | null;
  qr_code_data: string;
  qr_image_url?: string | null;
  photo_url?: string | null;
  invoice_url?: string | null;
  is_archived: boolean;
  created_at: string;
  updated_at: string;
}

export interface AssetListResponse {
  items: Asset[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface StatusHistoryItem {
  id: number;
  previous_status?: string | null;
  new_status: string;
  changed_by?: number | null;
  changed_by_name?: string | null;
  remarks?: string | null;
  changed_at: string;
}

export interface AssetJourneyEvent {
  id: string;
  event_type: "STATUS" | "MOVEMENT" | "TICKET" | "SERVICE";
  title: string;
  subtitle?: string | null;
  timestamp: string;
  actor_name: string;
  status?: string | null;
  remarks?: string | null;
}

export interface ServiceEventPart {
  id: number;
  spare_part_id?: number | null;
  part_name: string;
  part_number?: string | null;
  quantity: number;
  unit_cost: string | number;
  total_cost: string | number;
}

export interface ServiceEvent {
  id: number;
  service_number: string;
  asset_db_id: number;
  asset_id: string;
  asset_name: string;
  asset_category: string;
  location_name: string;
  ticket_id?: number | null;
  ticket_number?: string | null;
  event_type: ServiceEventType;
  event_timestamp: string;
  title: string;
  description?: string | null;
  findings?: string | null;
  actions_performed?: string | null;
  next_service_date?: string | null;
  is_next_service_overdue: boolean;
  work_result: string;
  technician_id?: number | null;
  technician_name?: string | null;
  vendor_id?: number | null;
  vendor_name?: string | null;
  service_provider?: string | null;
  labor_cost: string | number;
  parts_cost: string | number;
  total_cost: string | number;
  downtime_start?: string | null;
  downtime_end?: string | null;
  downtime_minutes: number;
  status_before?: string | null;
  status_after?: string | null;
  parts_summary?: string | null;
  parts_used: ServiceEventPart[];
  warranty_claim_number?: string | null;
  is_unplanned: boolean;
  is_archived: boolean;
  attachments: { id: number; file_name: string; url: string; mime_type: string; file_size: number; created_at: string }[];
  created_by_name?: string | null;
  created_at: string;
}

export interface LifecycleEvent {
  id: number;
  asset_id: number;
  previous_stage?: string | null;
  new_stage: string;
  location_id?: number | null;
  location_name?: string | null;
  custodian_name?: string | null;
  actor_name: string;
  approved_by_name?: string | null;
  approval_status: string;
  reference_number?: string | null;
  remarks?: string | null;
  event_at: string;
}

export interface SpareCategory {
  id: number;
  code: string;
  name: string;
  description?: string | null;
  is_active: boolean;
}

export interface SparePart {
  id: number;
  sku: string;
  barcode?: string | null;
  name: string;
  spare_category_id: number;
  category_code: string;
  category_name: string;
  manufacturer: string;
  part_number: string;
  unit_of_measure: string;
  unit_cost: string | number;
  quantity_on_hand: number;
  reserved_quantity: number;
  available_quantity: number;
  minimum_stock: number;
  maximum_stock?: number | null;
  reorder_quantity: number;
  is_low_stock: boolean;
  is_reorder_needed: boolean;
  stock_valuation: string | number;
  preferred_vendor_id?: number | null;
  preferred_vendor_name?: string | null;
  location_id?: number | null;
  location_name?: string | null;
  storage_location?: string | null;
  shelf_bin?: string | null;
  compatible_categories: string[];
  compatible_models: string[];
  is_active: boolean;
  notes?: string | null;
  attachments: { id: number; file_name: string; url: string; created_at: string }[];
}

export interface SpareStockTransaction {
  id: number;
  transaction_number: string;
  spare_part_id: number;
  sku: string;
  part_name: string;
  transaction_type: string;
  quantity: number;
  quantity_before: number;
  quantity_after: number;
  reserved_before: number;
  reserved_after: number;
  unit_cost: string | number;
  total_cost: string | number;
  from_location_name?: string | null;
  to_location_name?: string | null;
  ticket_number?: string | null;
  asset_code?: string | null;
  approval_status: string;
  performed_by_name: string;
  approved_by_name?: string | null;
  reference_no?: string | null;
  remarks?: string | null;
  created_at: string;
}

export interface BudgetPlan {
  id: number;
  budget_code: string;
  title: string;
  fiscal_year: number;
  period_type: "ANNUAL" | "QUARTERLY";
  quarter?: number | null;
  version: number;
  status: string;
  department_id?: number | null;
  department_name?: string | null;
  category_id?: number | null;
  category_name?: string | null;
  planned_procurement_budget: string | number;
  maintenance_budget: string | number;
  replacement_budget: string | number;
  spare_parts_budget: string | number;
  warranty_renewal_budget: string | number;
  inflation_rate_pct: string | number;
  growth_rate_pct: string | number;
  approved_budget_total: string | number;
  notes?: string | null;
  created_by_name?: string | null;
  approved_by_name?: string | null;
  approved_at?: string | null;
  rejected_by_name?: string | null;
  rejected_at?: string | null;
  decision_reason?: string | null;
  metrics: {
    period_start: string;
    period_end: string;
    total_planned: number;
    total_actual: number;
    total_forecasted_demand: number;
    variance: number;
    utilization_pct: number;
    breakdown: { bucket: string; planned: number; actual: number; forecasted_demand: number; variance: number }[];
    likely_open_ticket_cost: number;
    estimated_warranty_renewals: number;
    forecasted_replacement_demand: number;
    multi_year_forecast: { fiscal_year: number; procurement: number; maintenance: number; replacement: number; spare_parts: number; warranty_renewal: number; total: number }[];
  };
}

export interface ReplacementAnalysisItem {
  id: number;
  asset_id: string;
  name: string;
  category_id: number;
  category_code: string;
  category_name: string;
  location_name: string;
  department_name?: string | null;
  status: string;
  lifecycle_stage: string;
  purchase_date?: string | null;
  purchase_cost: number;
  has_cost_override: boolean;
  current_replacement_cost: number;
  projected_replacement_cost: number;
  accumulated_maintenance_cost: number;
  last_year_maintenance_cost: number;
  annualized_maintenance_cost: number;
  estimated_future_cost: number;
  repair_count: number;
  unplanned_repair_count: number;
  downtime_hours: number;
  asset_age_years: number;
  useful_life_years: number;
  remaining_useful_life_years: number;
  warranty_state: WarrantyState;
  warranty_days_remaining?: number | null;
  repair_vs_replacement_ratio_pct: number;
  annual_repair_ratio_pct: number;
  priority_score: number;
  priority: "CRITICAL" | "HIGH" | "MEDIUM" | "LOW" | "NONE";
  recommendation: "REPLACE_NOW" | "PLAN_REPLACEMENT" | "MONITOR" | "RETAIN";
  confidence: "HIGH" | "MEDIUM" | "LOW";
  economically_unfavorable: boolean;
  proposed_replacement_date: string;
  triggered_rules: { code: string; label: string }[];
  replacement_notes?: string | null;
  replaced_by_asset_id?: string | null;
}

export interface TicketUpdate {
  id: number;
  ticket_id: number;
  updated_by: number;
  updated_by_name: string;
  previous_status?: string | null;
  new_status: string;
  repair_notes: string;
  spare_parts_used?: string | null;
  photo_url?: string | null;
  created_at: string;
}

export interface MaintenanceTicket {
  id: number;
  ticket_number: string;
  asset_db_id: number;
  asset_id: string;
  asset_name: string;
  asset_category: string;
  asset_status: string;
  location_id: number;
  location_name: string;
  fault_category: string;
  description: string;
  priority: "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
  status: "OPEN" | "ASSIGNED" | "IN_PROGRESS" | "WAITING_SPARE_PARTS" | "RESOLVED" | "CLOSED";
  reported_by: number;
  reported_by_name: string;
  assigned_to?: number | null;
  assigned_to_name?: string | null;
  reported_at: string;
  due_date?: string | null;
  resolved_at?: string | null;
  closed_at?: string | null;
  resolution_summary?: string | null;
  remarks?: string | null;
  supporting_photo_url?: string | null;
  is_overdue: boolean;
  updates: TicketUpdate[];
}

export interface AssetMovement {
  id: number;
  movement_number: string;
  asset_db_id: number;
  asset_id: string;
  asset_name: string;
  asset_category: string;
  from_location_id: number;
  from_location_name: string;
  to_location_id: number;
  to_location_name: string;
  transfer_date: string;
  issued_to?: string | null;
  requested_by: number;
  requested_by_name: string;
  approved_by?: number | null;
  approved_by_name?: string | null;
  approval_status: "PENDING" | "APPROVED" | "REJECTED" | "COMPLETED";
  reason: string;
  remarks?: string | null;
  decision_reason?: string | null;
  decided_at?: string | null;
  created_at: string;
}

export interface InventoryCategorySummary {
  category_id: number;
  code: string;
  name: string;
  total_assets: number;
  in_store_count: number;
  working_count: number;
  under_repair_count: number;
  not_working_count: number;
  low_stock_threshold: number;
  is_low_stock: boolean;
}

export interface InventoryTransaction {
  id: number;
  transaction_number: string;
  asset_db_id: number;
  asset_id: string;
  asset_name: string;
  category_code: string;
  category_name: string;
  location_name: string;
  transaction_type: string;
  quantity: number;
  issued_to?: string | null;
  performed_by_name: string;
  remarks?: string | null;
  created_at: string;
}

export interface StationNodeSummary {
  location_id: number;
  location_code: string;
  name: string;
  location_type: LocationType;
  metro_line: MetroLine;
  map_x?: number | null;
  map_y?: number | null;
  sequence_order: number;
  total_assets: number;
  working_count: number;
  not_working_count: number;
  under_repair_count: number;
  in_store_count: number;
  retired_count: number;
  open_tickets_count: number;
  critical_tickets_count: number;
  expiring_warranty_count: number;
  health_status: "GREEN" | "AMBER" | "RED" | "GREY";
  fault_density_pct: number;
}

export interface ActivityTickerItem {
  id: number;
  asset_id: string;
  event_label: string;
  location_name: string;
  timestamp: string;
  time_display: string;
  severity: "INFO" | "WARNING" | "CRITICAL";
}

export interface DashboardCounters {
  total_assets: number;
  working: number;
  not_working: number;
  in_store: number;
  under_repair: number;
  retired: number;
  open_tickets: number;
  overdue_tickets: number;
  expiring_warranty_30d: number;
  low_stock_categories: number;
  warranty_alert_days?: number;
  expiring_warranty_count?: number;
  expired_warranty_count?: number;
  active_warranty_count?: number;
  missing_warranty_count?: number;
  high_priority_replacements?: number;
  overdue_service_count?: number;
  low_stock_spare_parts?: number;
}

export interface DashboardResponse {
  counters: DashboardCounters;
  nodes: StationNodeSummary[];
  ticker: ActivityTickerItem[];
}

export interface StationDetailPanel {
  node: StationNodeSummary;
  category_breakdown: { category_code: string; category_name: string; count: number }[];
  recent_tickets: {
    id: number;
    ticket_number: string;
    asset_id: string;
    fault_category: string;
    priority: string;
    status: string;
    reported_at: string;
  }[];
  assets: {
    id: number;
    asset_id: string;
    name: string;
    category_code: string;
    category_name: string;
    status: AssetStatus;
    assigned_to_name?: string | null;
    warranty_end?: string | null;
  }[];
}

export interface AppNotification {
  id: number;
  title: string;
  message: string;
  notification_type: string;
  severity: "INFO" | "WARNING" | "CRITICAL";
  entity_type?: string | null;
  entity_id?: string | null;
  is_read: boolean;
  created_at: string;
}

export interface SystemSetting {
  id: number;
  key: string;
  value: string;
  category: string;
  description?: string | null;
  updated_at: string;
}
