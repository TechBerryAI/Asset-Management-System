export type ModuleKey =
  | 'dashboard'
  | 'employees'
  | 'vendors'
  | 'assets'
  | 'software'
  | 'assignments'
  | 'repairs'
  | 'returns'
  | 'reports'
  | 'audit'
  | 'ai_spend'
  | 'approvals'
  | 'tickets'
  | 'invoices';

export type AccessLevel = 'read' | 'write';

export interface User {
  id: number;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
  department?: Department | null;
  designation?: string | null;
  permissions: Partial<Record<ModuleKey, AccessLevel | 'none'>>;
}

export type Department = 'Accounts' | 'HR' | 'Operations' | 'IT Admin';

export interface Employee {
  id: number;
  employee_code: string;
  name: string;
  email: string;
  department: string;
  designation: string;
  location: string;
  joining_date: string | null;
  status: string;
  work_device?: 'PERSONAL' | 'CLIENT' | 'COMPANY' | null;
  has_assigned_assets?: boolean;
}

export interface EmployeeDetail extends Employee {
  assigned_assets: {
    asset_id: number;
    asset_code: string;
    asset_type_name: string;
    brand: string;
    model: string;
    assigned_date: string;
    status: string;
    team_department?: string | null;
  }[];
}

export interface Vendor {
  repair_email?: string | null;
  sales_email?: string | null;
  cc_emails?: string | null;
  expected_reply_days?: number | null;
  id: number;
  vendor_code: string;
  name: string;
  contact_person: string | null;
  email: string | null;
  phone: string | null;
  address: string | null;
  gst_number: string | null;
  status: string;
  has_supplied_assets?: boolean;
}

export interface VendorPurchasedAsset {
  asset_id: number;
  asset_code: string;
  asset_type_name: string;
  brand: string;
  model: string;
  purchase_date: string | null;
  status: string;
}

export interface VendorHistoryEvent {
  id: number;
  asset_id: number;
  asset_code: string;
  asset_type_name: string;
  brand: string;
  model: string;
  action: string;
  description: string;
  performed_by: string | null;
  timestamp: string;
}

export interface VendorDetail extends Vendor {
  assets: VendorPurchasedAsset[];
  history: VendorHistoryEvent[];
}

export interface AssetType {
  id: number;
  code: string;
  name: string;
  useful_life_years?: string | number | null;
  track_lifecycle?: boolean;
  asset_count?: number;
}

export interface AssetSpec {
  id?: number;
  asset_id?: number;
  processor?: string | null;
  generation?: string | null;
  ram?: string | null;
  ram_type?: string | null;
  storage?: string | null;
  storage_type?: string | null;
  gpu?: string | null;
  gpu_memory?: string | null;
  operating_system?: string | null;
  screen_size?: string | null;
  resolution?: string | null;
  panel_type?: string | null;
  ports?: string | null;
  connection_type?: string | null;
  storage_capacity?: string | null;
  interface?: string | null;
  cable_type?: string | null;
  length?: string | null;
  connector?: string | null;
  other_details?: Record<string, unknown> | null;
}

export type WarrantyStatus = 'NONE' | 'ACTIVE' | 'EXPIRING_SOON' | 'EXPIRED';
export type AssetHealthStatus = 'HEALTHY' | 'ATTENTION' | 'CRITICAL' | 'OUT_OF_SERVICE';

export interface AssetHealthIndicator {
  rule: string;
  level: 'ATTENTION' | 'CRITICAL';
  message: string;
}

export interface AssetHealth {
  asset_id: number;
  status: AssetHealthStatus;
  summary: string;
  reasons: string[];
  indicators: AssetHealthIndicator[];
  missing_data?: string[];
  repair_count: number;
  recent_repair_count?: number;
  repairs_without_cost?: number;
  repair_cost: string | number | null;
  purchase_cost: string | number | null;
  current_value?: string | number | null;
  open_repair_cost?: string | number | null;
  lifecycle_tracked?: boolean;
  asset_age_years?: string | number | null;
  age_source?: 'FIRST_ACTIVE_DATE' | 'IN_SERVICE_DATE' | 'PURCHASE_DATE' | null;
  age_date?: string | null;
  useful_life_years?: string | number | null;
}
export type AttachmentKind = 'BILL' | 'WARRANTY_CARD';

/** The invoice an asset was registered from (Assets → Add asset → From an invoice PDF). */
export interface SourceInvoice {
  import_id: number;
  reference_no: string | null;
  invoice_no: string | null;
  invoice_date: string | null;
  vendor_name: string | null;
}

export interface AssetAttachment {
  id: number;
  kind: AttachmentKind;
  original_filename: string;
  content_type: string;
  size_bytes: number;
  uploaded_by: string | null;
  created_at: string;
}

export interface AssetListItem {
  id: number;
  asset_code: string;
  asset_type_code: string;
  asset_type_name: string;
  brand: string;
  model: string;
  /** null only for a stock-count asset whose serial has not been recorded yet. */
  serial_number: string | null;
  vendor_name: string | null;
  status: string;
  condition: string;
  location: string | null;
  in_server_room?: boolean;
  server_room_in_use?: boolean;
  purchase_date: string | null;
  warranty_expiry_date?: string | null;
  warranty_status?: WarrantyStatus;
  current_employee_name: string | null;
  current_employee_code: string | null;
  health_status?: AssetHealthStatus | null;
  health_reason?: string | null;
  /** Only a record that was never used may be deleted; a used asset is dumped instead. */
  can_delete?: boolean;
  issued_accessories?: Record<string, boolean> | null;
}

export interface AssignmentMember {
  id: number;
  employee_code: string;
  name: string;
}

export interface AssetDetail {
  id: number;
  asset_code: string;
  asset_type: AssetType;
  vendor_id: number | null;
  vendor_name: string | null;
  brand: string;
  model: string;
  serial_number: string | null;
  purchase_date: string | null;
  purchase_cost: string | number | null;
  received_date: string | null;
  first_active_date?: string | null;
  in_service_date?: string | null;
  manufacturing_date?: string | null;
  location: string | null;
  in_server_room?: boolean;
  server_room_in_use?: boolean;
  status: string;
  condition: string;
  notes: string | null;
  warranty_months: number | null;
  warranty_expiry_date: string | null;
  warranty_status: WarrantyStatus;
  warranty_days_remaining?: number | null;
  dumped_at?: string | null;
  dump_reason?: string | null;
  lost_at?: string | null;
  lost_reason?: string | null;
  repair_summary?: {
    count: number;
    total_cost: string | number | null;
  } | null;
  attachments: AssetAttachment[];
  source_invoice?: SourceInvoice | null;
  specifications: AssetSpec | null;
  current_assignment: {
    id: number;
    assignment_code: string;
    assignment_kind?: string;
    team_department?: string | null;
    employee_id: number | null;
    employee_code: string | null;
    employee_name: string | null;
    assigned_date: string;
    condition: string | null;
    remarks: string | null;
    accessories?: Record<string, boolean> | null;
    members?: AssignmentMember[];
  } | null;
  history: {
    id: number;
    action: string;
    description: string;
    performed_by: string | null;
    performed_by_email?: string | null;
    timestamp: string;
    from_employee_name: string | null;
    to_employee_name: string | null;
  }[];
}

export interface Assignment {
  id: number;
  assignment_code: string;
  asset_id: number;
  asset_code: string;
  asset_type_name?: string | null;
  brand: string;
  model: string;
  assignment_kind?: string;
  team_department?: string | null;
  employee_id: number | null;
  employee_code: string | null;
  employee_name: string | null;
  members?: AssignmentMember[];
  assigned_date: string;
  returned_date: string | null;
  assigned_by: string | null;
  condition: string | null;
  remarks: string | null;
  accessories?: Record<string, boolean> | null;
  is_current: boolean;
}

export interface Repair {
  id: number;
  asset_id: number;
  asset_code: string;
  brand: string;
  model: string;
  repair_date: string;
  problem: string;
  repair_vendor: string | null;
  repair_cost: string | number | null;
  returned_date: string | null;
  status: string;
  previous_status?: string | null;
  remarks: string | null;
  issued_accessories?: Record<string, boolean> | null;
}

export interface AssetReturn {
  id: number;
  asset_id: number;
  asset_code: string;
  employee_id: number | null;
  employee_name: string;
  team_department?: string | null;
  return_date: string;
  condition: string | null;
  accessories: Record<string, boolean> | null;
  missing_accessories?: string[];
  unexpected_accessories?: string[];
  remarks: string | null;
}

export interface DashboardTypeCount {
  type_code: string;
  type_name: string;
  count: number;
  available: number;
  assigned: number;
  under_repair: number;
  dumped: number;
  lost: number;
}

export interface DashboardData {
  total_assets: number;
  by_status: { status: string; count: number }[];
  by_type: DashboardTypeCount[];
  recent_activity: {
    id: number;
    asset_id: number;
    asset_code: string;
    brand: string;
    model: string;
    action: string;
    description: string;
    timestamp: string;
  }[];
  health_counts?: DashboardHealthCounts;
  needs_attention?: DashboardNeedsAttention[];
}

export interface DashboardHealthCounts {
  healthy: number;
  attention: number;
  critical: number;
  out_of_service: number;
}

export interface DashboardNeedsAttention {
  asset_id: number;
  asset_code: string;
  brand: string;
  model: string;
  status: string;
  health_status: 'ATTENTION' | 'CRITICAL';
  reason: string | null;
}

// ---------------------------------------------------------------------------- software
// Money arrives as strings (Decimal). Stored status, effective status, renewal state, and every
// derived cost are computed by the server; the UI renders them and never recomputes expiry.

export type SoftwareProductStatus = 'ACTIVE' | 'INACTIVE' | 'ARCHIVED';
export type SoftwareSubscriptionStatus =
  | 'ACTIVE'
  | 'TRIAL'
  | 'PENDING'
  | 'SUSPENDED'
  | 'EXPIRED'
  | 'CANCELLED'
  | 'RENEWING'
  | 'ARCHIVED';
export type SoftwareRenewalState =
  | 'AWAITING_CONFIRMATION'
  | 'DUE'
  | 'OVERDUE'
  | 'MISSING'
  | 'UPCOMING'
  | 'NOT_APPLICABLE'
  | '';
export type SoftwareSpendBasis = 'ACTUAL' | 'BUDGET' | 'NONE';
export type SoftwareAllocationTarget = 'EMPLOYEE' | 'DEPARTMENT' | 'ORGANIZATION' | 'SERVICE_ACCOUNT';
export type SoftwareAttachmentKind = 'INVOICE' | 'CONTRACT' | 'PURCHASE_ORDER' | 'LICENSE_AGREEMENT';
export type SoftwareLicenseModel =
  | 'PER_USER'
  | 'PER_SEAT'
  | 'ORGANIZATION'
  | 'CONCURRENT'
  | 'DEVICE'
  | 'VOLUME'
  | 'USAGE'
  | 'CONSUMPTION'
  | 'PERPETUAL';
export type SoftwareBillingCycle =
  | 'MONTHLY'
  | 'QUARTERLY'
  | 'HALF_YEARLY'
  | 'ANNUAL'
  | 'ONE_TIME'
  | 'USAGE'
  | 'CUSTOM';

type Money = string | number | null;

export interface SoftwareSubscription {
  id: number;
  product_id: number;
  plan_name: string;
  license_model: SoftwareLicenseModel | string;
  billing_cycle: SoftwareBillingCycle | string;
  custom_cycle_months: number | null;
  currency: string;
  unit_price: Money;
  period_cost: Money;
  seat_count: number | null;
  current_period_spend: Money;
  budget_amount: Money;
  start_date: string;
  renewal_date: string | null;
  trial_end_date: string | null;
  cancellation_effective_date: string | null;
  auto_renew: boolean;
  /** Stored status as an admin set it. */
  status: SoftwareSubscriptionStatus | string;
  contract_reference: string | null;
  purchase_order_reference: string | null;
  notes: string | null;
  cost_owner_department?: string | null;
  onboarded_on?: string | null;
  created_at?: string | null;
  updated_at?: string | null;

  stored_status: SoftwareSubscriptionStatus | string;
  effective_status: SoftwareSubscriptionStatus | string;
  renewal_state: SoftwareRenewalState | string;
  days_until_renewal: number | null;
  health_level: string | null;
  health_reasons: string[];

  months_in_cycle: number | null;
  monthly_recurring: Money;
  annualized_recurring: Money;
  cost_per_seat_per_period: Money;
  one_time_expenditure: Money;
  committed_period_cost: Money;
  actual_usage_spend: Money;
  /** The budget, an estimate. Never actual spend. */
  estimated_usage_spend: Money;
  spend_basis: SoftwareSpendBasis | string;
  open_allocated_quantity: number;
  unused_seats: number | null;
  unused_monthly_cost: Money;
}

export interface SoftwareAllocation {
  id: number;
  subscription_id: number;
  product_id: number | null;
  product_name: string | null;
  plan_name: string | null;
  target_type: SoftwareAllocationTarget | string;
  employee_id: number | null;
  employee_name: string | null;
  department: string | null;
  label: string | null;
  quantity: number;
  allocated_at: string;
  revoked_at: string | null;
  notes: string | null;
  is_open: boolean;
}

export interface SoftwareRenewalTerm {
  id: number;
  subscription_id: number;
  renewed_at: string;
  actor_email: string | null;
  performed_by: string | null;
  previous_plan_name: string;
  new_plan_name: string;
  previous_start_date: string;
  new_start_date: string;
  previous_renewal_date: string | null;
  new_renewal_date: string | null;
  previous_billing_cycle: string;
  new_billing_cycle: string;
  previous_custom_cycle_months: number | null;
  new_custom_cycle_months: number | null;
  license_model: string;
  currency: string;
  previous_unit_price: Money;
  new_unit_price: Money;
  previous_period_cost: Money;
  new_period_cost: Money;
  previous_seat_count: number | null;
  new_seat_count: number | null;
  auto_renew: boolean;
  contract_reference: string | null;
  purchase_order_reference: string | null;
}

export interface SoftwareCostChange {
  id: number;
  subscription_id: number;
  source: 'EDIT' | 'RENEWAL' | string;
  renewal_term_id: number | null;
  previous_unit_price: Money;
  new_unit_price: Money;
  previous_period_cost: Money;
  new_period_cost: Money;
  previous_seat_count: number | null;
  new_seat_count: number | null;
  previous_currency: string | null;
  new_currency: string | null;
  previous_billing_cycle: string | null;
  new_billing_cycle: string | null;
  previous_custom_cycle_months: number | null;
  new_custom_cycle_months: number | null;
  actor_email: string | null;
  created_at: string | null;
}

export interface SoftwareHistoryEvent {
  id: number;
  product_id: number;
  subscription_id: number | null;
  action: string;
  description: string;
  performed_by: string | null;
  actor_email: string | null;
  event_date: string | null;
  metadata: Record<string, unknown> | null;
  created_at: string | null;
}

export interface SoftwareAttachment {
  id: number;
  product_id: number;
  kind: SoftwareAttachmentKind | string;
  original_filename: string;
  content_type: string;
  size_bytes: number;
  uploaded_by: string | null;
  created_at: string;
}

export interface SoftwareSubscriptionDetail extends SoftwareSubscription {
  product_name: string | null;
  allocations: SoftwareAllocation[];
  renewal_terms: SoftwareRenewalTerm[];
  cost_changes: SoftwareCostChange[];
}

export interface SoftwareProduct {
  id: number;
  name: string;
  version: string | null;
  vendor_id: number | null;
  vendor_name: string | null;
  category: string | null;
  software_type: string | null;
  description: string | null;
  website: string | null;
  product_url: string | null;
  status: SoftwareProductStatus | string;
  owner_employee_id: number | null;
  owner_name: string | null;
  department: string | null;
  notes: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface SoftwareProductListItem extends SoftwareProduct {
  subscription_count: number;
  open_allocated_quantity: number;
  purchased_seats: number | null;
  utilization_percent: Money;
  next_renewal_date: string | null;
  worst_renewal_state: SoftwareRenewalState | string | null;
  monthly_recurring_by_currency: Record<string, string | number>;
  subscriptions: SoftwareSubscription[];
}

export interface SoftwareProductDetail extends SoftwareProduct {
  subscriptions: SoftwareSubscriptionDetail[];
  history: SoftwareHistoryEvent[];
  attachments: SoftwareAttachment[];
  health_level: string | null;
  health_reasons: string[];
}

export interface SoftwareCurrencyTotals {
  currency: string;
  monthly_recurring: string | number;
  annualized_recurring: string | number;
  one_time: string | number;
  /** Actual usage spend only. Budget is separate and is never added to it. */
  actual_usage: string | number;
  budget: string | number;
  spend_basis: SoftwareSpendBasis | string;
  unused_monthly: string | number;
  omitted_unknown_price_count: number;
  subscription_count: number;
}

export interface SoftwareSummary {
  product_count: number;
  active_product_count: number;
  subscription_count: number;
  open_allocation_count: number;
  by_effective_status: Record<string, number>;
  by_renewal_state: Record<string, number>;
  renewals_due_30_days: number;
  awaiting_confirmation_count: number;
  overdue_count: number;
  critical_count: number;
  warning_count: number;
  by_currency: SoftwareCurrencyTotals[];
}

export interface SoftwareRenewalRow {
  subscription_id: number;
  product_id: number;
  product_name: string;
  vendor_name: string | null;
  plan_name: string;
  currency: string;
  period_cost: Money;
  renewal_date: string | null;
  days_until_renewal: number | null;
  auto_renew: boolean;
  stored_status: string;
  effective_status: string;
  renewal_state: SoftwareRenewalState | string;
}

export interface SoftwareBreakdownRow {
  key: string;
  label: string;
  subscription_count: number;
  monthly_recurring: string | number;
  annualized_recurring: string | number;
  one_time: string | number;
  actual_usage: string | number;
  budget: string | number;
}

export interface SoftwareRenewalExposure {
  window_days: number;
  subscription_count: number;
  committed_period_cost: string | number;
}

export interface SoftwareCurrencyAnalytics {
  currency: string;
  by_vendor: SoftwareBreakdownRow[];
  by_category: SoftwareBreakdownRow[];
  renewal_exposure: SoftwareRenewalExposure[];
}

export interface SoftwareAnalytics {
  by_currency: SoftwareCurrencyAnalytics[];
  monthly_series: { month: string; monthly_recurring: Record<string, string | number> }[];
}

export interface AuditChange {
  entity: string;
  id?: number | null;
  field: string;
  old: unknown;
  new: unknown;
}

export interface AuditRecord {
  id: number;
  created_at: string;
  entity_type: string;
  entity_id?: number | null;
  asset_id?: number | null;
  asset_code?: string | null;
  action: string;
  summary?: string | null;
  changes: AuditChange[];
  reason?: string | null;
  details?: Record<string, unknown> | null;
  actor_user_id?: number | null;
  actor_name?: string | null;
  actor_email?: string | null;
  source: string;
  reference_no?: string | null;
  file_ids: number[];
}

export interface AuditPage {
  items: AuditRecord[];
  total: number;
  limit: number;
  offset: number;
}

export interface AssetAuditHistory {
  items: AuditRecord[];
  total: number;
  limit: number;
  truncated: boolean;
}

export type AgentPresence = 'online' | 'offline' | 'stale';

export interface AgentPolicySnapshot {
  location_reporting_enabled: boolean;
  location_mode: string;
  location_interval_minutes: number;
  heartbeat_interval_minutes: number;
}

export interface AgentDevice {
  server_device_id: string;
  client_device_id: string;
  hostname: string;
  asset_id: number | null;
  asset_code: string | null;
  employee_id: number | null;
  employee_name: string | null;
  registration_status: string;
  agent_version: string | null;
  last_heartbeat_at: string | null;
  last_seen_at: string | null;
  last_location_at: string | null;
  location_status: string | null;
  last_latitude: number | null;
  last_longitude: number | null;
  last_accuracy_meters: number | null;
  last_location_source: string | null;
  last_location_approximate: boolean | null;
  location_is_stale: boolean;
  presence: AgentPresence;
  serial_matches_asset: boolean | null;
  enrolled_at: string;
  location_health?: string | null;
  manufacturer?: string | null;
  model?: string | null;
  reported_serial?: string | null;
  os_edition?: string | null;
  os_version?: string | null;
  os_architecture?: string | null;
  consent_notice_version?: number | null;
  pending_event_count?: number | null;
  revoked_at?: string | null;
  disabled_at?: string | null;
  deregistered_at?: string | null;
  credential_expires_at?: string | null;
  asset_type_name?: string | null;
  asset_status?: string | null;
  employee_code?: string | null;
  employee_department?: string | null;
  assignment_status?: string | null;
  location_empty_reason?: string | null;
  policy?: AgentPolicySnapshot | null;
  credential_status?: string | null;
}

export interface AgentLocationPoint {
  event_id: string;
  latitude: number;
  longitude: number;
  accuracy_meters: number | null;
  source: string;
  is_approximate: boolean;
  recorded_at: string;
  received_at: string;
  is_stale: boolean;
}

export interface AgentLocationHistoryPage {
  items: AgentLocationPoint[];
  total: number;
  limit: number;
  offset: number;
}

export interface AiCurrencyAmount {
  currency: string;
  /** Contracted: fixed recurring plans, per month. */
  monthly: string;
  annual: string;
  possible_saving_monthly: string;
  unpriced_plans: number;
  /** Usage and API plans: what was recorded as billed this month. */
  usage_this_month: string;
  /** Monthly budget of usage plans with nothing recorded this month yet. Never added to usage. */
  usage_budget_not_reported: string;
  one_time_this_month: string;
  one_time_this_year: string;
  /** Contracted + usage recorded this month + one-time purchases dated this month. */
  combined_this_month: string;
}

export interface AiSpendSummary {
  as_of: string;
  totals: AiCurrencyAmount[];
  active_tools: number;
  tools_added_this_month: number;
  active_plans: number;
  seats_bought: number;
  seats_used: number;
  unused_seats: number;
  renewals_due_30_days: number;
  usage_plans: number;
  /** Trial, pending and suspended plans, left out of the totals until they are Active. */
  not_counted_plans: number;
}

export interface AiToolRow {
  product_id: number;
  product_name: string;
  vendor_name: string | null;
  departments: string[];
  currency: string;
  plan_count: number;
  seats_bought: number | null;
  seats_used: number;
  unused_seats: number | null;
  monthly_cost: string;
  annual_cost: string;
  usage_this_month: string;
  possible_saving_monthly: string;
  next_renewal_date: string | null;
  onboarded_on: string | null;
  unpriced_plans: number;
}

export interface AiDepartmentRow {
  department: string;
  currency: string;
  tool_count: number;
  seats_bought: number;
  seats_used: number;
  monthly_cost: string;
  annual_cost: string;
  usage_this_month: string;
}

export interface AiTrendPoint {
  month: string;
  monthly_by_currency: Record<string, string>;
  usage_by_currency: Record<string, string>;
  one_time_by_currency: Record<string, string>;
}

export interface AiRenewalRow {
  subscription_id: number;
  product_id: number;
  product_name: string;
  plan_name: string;
  vendor_name: string | null;
  currency: string;
  period_cost: string | null;
  renewal_date: string | null;
  days_until_renewal: number | null;
  auto_renew: boolean;
  renewal_state: string;
}

export interface AiUsageRow {
  subscription_id: number;
  product_id: number;
  product_name: string;
  plan_name: string;
  department: string;
  currency: string;
  status: string;
  this_month: string | null;
  last_month: string | null;
  budget_monthly: string | null;
  basis: 'ACTUAL' | 'BUDGET' | 'NONE';
  over_budget: boolean;
  last_recorded_month: string | null;
}

export interface AiOneTimeRow {
  subscription_id: number;
  product_id: number;
  product_name: string;
  plan_name: string;
  vendor_name: string | null;
  department: string;
  currency: string;
  amount: string | null;
  charged_on: string;
  status: string;
}

export interface AiNotCountedRow {
  subscription_id: number;
  product_id: number;
  product_name: string;
  plan_name: string;
  department: string;
  status: string;
  currency: string;
  monthly_cost: string | null;
  trial_end_date: string | null;
  renewal_date: string | null;
  reason: string;
}

export interface AiAlert {
  kind: 'RENEWAL' | 'NEW_TOOL' | 'UNUSED_SEATS' | 'BUDGET_EXCEEDED' | 'USAGE_MISSING' | string;
  severity: 'critical' | 'warning' | 'info' | string;
  product_id: number;
  product_name: string;
  subscription_id: number | null;
  plan_name: string | null;
  message: string;
  currency: string | null;
  amount: string | null;
}

/** What a usage-based software plan was billed in one month (YYYY-MM). */
export interface SoftwareUsageEntry {
  id: number;
  subscription_id: number;
  month: string;
  amount: string;
  currency: string;
  note: string | null;
  recorded_by: string | null;
  updated_at: string | null;
}

export interface InspectionRule {
  stage: string;
  label: string;
  required: boolean;
  min_photos: number;
  applies: boolean;
}

export interface InspectionTemplate {
  asset_id: number;
  asset_code: string;
  kind: 'computer' | 'default';
  rule: InspectionRule;
  checklist: { key: string; label: string }[];
  check_values: string[];
  overall_conditions: string[];
  photo_slots: string[];
  previous_inspection_id: number | null;
}

export interface InspectionPhoto {
  id: number;
  label: string | null;
  file_name: string;
  size_bytes: number;
  width: number | null;
  height: number | null;
  checksum_sha256: string;
  uploaded_by: string | null;
  uploaded_at: string;
}

export interface Inspection {
  id: number;
  asset_id: number;
  asset_code: string | null;
  stage: string;
  stage_label: string;
  related_type: string | null;
  related_id: number | null;
  checklist: Record<string, string>;
  checklist_labels: Record<string, string>;
  overall_condition: string;
  notes: string | null;
  employee_id: number | null;
  employee_name: string | null;
  photo_count: number;
  inspected_by: string | null;
  inspected_by_email: string | null;
  inspected_at: string;
  photos: InspectionPhoto[];
}

export interface InspectionCompare {
  current: Inspection;
  previous: Inspection | null;
}

export interface InspectionRules {
  applies_to: 'all' | 'tracked' | 'computers';
  other_types_min_photos: number;
  stages: Record<string, { required: boolean; min_photos: number }>;
}

export interface OutboxEmail {
  id: number;
  reference_no: string | null;
  template_code: string | null;
  kind: string;
  to_addrs: string;
  cc_addrs: string | null;
  subject: string;
  body: string;
  attachment_file_ids: number[];
  related_type: string | null;
  related_id: number | null;
  asset_id: number | null;
  vendor_id: number | null;
  vendor_name: string | null;
  parent_id: number | null;
  status: 'QUEUED' | 'SENT' | 'FAILED' | 'CANCELLED' | string;
  attempts: number;
  last_error: string | null;
  next_attempt_at: string | null;
  sent_at: string | null;
  expects_reply: boolean;
  reminder_count: number;
  next_reminder_at: string | null;
  replied_at: string | null;
  replied_by: string | null;
  escalated_at: string | null;
  created_by: string | null;
  created_at: string;
}

export interface EmailDraft {
  template_code: string;
  reference_no: string;
  vendor_id: number | null;
  vendor_name: string | null;
  to: string[];
  cc: string[];
  allowed_to: string[];
  subject: string;
  body: string;
  attachments: { id: number; label: string | null; file_name: string }[];
  smtp_ready: boolean;
}

export interface EmailTemplateRow {
  code: string;
  name: string;
  subject: string;
  body: string;
  active: boolean;
  customized: boolean;
  placeholders: string[];
  updated_by: string | null;
  updated_at: string | null;
}

export interface SmtpSettings {
  host: string;
  port: number;
  use_tls: boolean;
  username: string;
  from_address: string;
  from_name: string;
  company_name: string;
  it_admin_email: string;
  default_reply_days: number;
  max_reminders: number;
  password_set: boolean;
}

export type ApprovalType = 'PROCUREMENT' | 'REPLACEMENT' | 'DISPOSAL' | 'OTHER';

export interface ApprovalStepRow {
  id: number;
  round: number;
  step_no: number;
  label: string;
  status: string;
  approver_names: string[];
  time_limit_days: number;
  due_at: string | null;
  reminded_at: string | null;
  acted_by_name: string | null;
  comment: string | null;
  acted_at: string | null;
}

export interface ApprovalDocument {
  id: number;
  file_name: string;
  content_type: string;
  size_bytes: number;
  checksum_sha256: string;
  uploaded_by: string | null;
  uploaded_at: string;
}

export interface ApprovalRequestRow {
  id: number;
  reference_no: string | null;
  request_type: ApprovalType;
  status: string;
  title: string;
  details: string | null;
  asset_id: number | null;
  asset_code: string | null;
  item_description: string | null;
  specifications: string | null;
  quantity: number | null;
  estimated_cost: string | null;
  currency: string;
  vendor_ids: number[];
  rule_name: string | null;
  current_step: number | null;
  current_step_label: string | null;
  round: number;
  requested_by_user_id: number | null;
  requested_by_name: string;
  department?: Department | null;
  submitted_at: string | null;
  decided_at: string | null;
  completed_at: string | null;
  completion_note: string | null;
  created_at: string;
  updated_at: string;
  steps: ApprovalStepRow[];
  documents: ApprovalDocument[];
  can_act: boolean;
  can_edit: boolean;
  stage: string;
  stage_label: string;
  quotations: ApprovalQuotation[];
  selected_quotation_id: number | null;
  quotation_requested_at: string | null;
  order_placed_at: string | null;
  order_reference: string | null;
  order_vendor_name: string | null;
  order_note: string | null;
  ordered_by: string | null;
  can_quote: boolean;
  can_order: boolean;
  can_complete: boolean;
  can_resend: boolean;
  can_reassign: boolean;
  quoted_amount: string | null;
}

export interface ApprovalQuotation {
  id: number;
  vendor_id: number | null;
  vendor_name: string;
  amount: string;
  currency: string;
  valid_until: string | null;
  delivery_days: number | null;
  notes: string | null;
  recorded_by: string | null;
  created_at: string;
  selected: boolean;
}

export interface ApprovalRuleStep {
  label: string;
  approver_user_ids: number[];
  time_limit_days: number;
}

export interface ApprovalRuleRow {
  id: number | null;
  request_type: ApprovalType;
  name: string;
  steps: ApprovalRuleStep[];
  active: boolean;
}

export interface ApprovalEvent {
  id: number;
  action: string;
  summary: string | null;
  reason: string | null;
  actor_name: string | null;
  created_at: string;
}

export interface ApprovalConfigChange {
  id: number;
  action: string;
  summary: string | null;
  actor_name: string | null;
  created_at: string;
}

export interface ApprovalSettings {
  require_disposal_approval: boolean;
  reminders_enabled: boolean;
  allow_self_approval: boolean;
  require_quotation: boolean;
}

export interface ApproverOption {
  id: number;
  name: string;
  email: string;
  role: string;
  department?: Department | null;
  can_approve: boolean;
}

export interface TicketComment {
  id: number;
  source: string;
  author_name: string | null;
  body: string;
  created_at: string;
}

export interface AssetTicketRow {
  id: number;
  ticket_no: string | null;
  source: string;
  external_system: string | null;
  external_ticket_id: string | null;
  external_url: string | null;
  external_status: string | null;
  asset_id: number | null;
  asset_code: string | null;
  asset_name: string | null;
  serial_number: string | null;
  asset_status: string | null;
  warranty_expiry_date: string | null;
  holder_department: string | null;
  employee_id: number | null;
  employee_name: string | null;
  reporter_code: string | null;
  reporter_name: string | null;
  asset_code_hint: string | null;
  serial_hint: string | null;
  title: string;
  description: string | null;
  priority: string;
  external_priority: string | null;
  status: string;
  status_label: string;
  needs_asset_match: boolean;
  match_method: string | null;
  repair_id: number | null;
  approval_request_id: number | null;
  resolution: string | null;
  resolved_at: string | null;
  closed_at: string | null;
  created_by: string | null;
  created_at: string;
  updated_at: string;
  comments: TicketComment[];
}

export interface IntegrationEventRow {
  id: number;
  system: string;
  direction: 'IN' | 'OUT';
  event_type: string;
  event_id: string | null;
  external_ticket_id: string | null;
  ticket_id: number | null;
  payload: Record<string, unknown> | null;
  status: string;
  attempts: number;
  last_error: string | null;
  next_attempt_at: string | null;
  processed_at: string | null;
  created_at: string;
}

export interface TasqberrySettings {
  enabled: boolean;
  base_url: string;
  status_path: string;
  health_path: string;
  timeout_seconds: number;
  max_attempts: number;
  status_map: Record<string, string>;
  webhook_secret_set: boolean;
  api_token_set: boolean;
  outbound_ready: boolean;
  webhook_path: string;
}

export interface InvoiceIssue {
  level: 'error' | 'warning';
  field: string;
  /** Every value the message is about; the review form marks each of them "Check". */
  fields?: string[];
  line: number | null;
  message: string;
}

export interface InvoiceItem {
  id?: number;
  line_no?: number;
  description: string | null;
  asset_type_id: number | null;
  brand: string | null;
  model: string | null;
  serial_number: string | null;
  unit_price: string | null;
  tax_amount: string | null;
  warranty_months: number | null;
  processor: string | null;
  ram: string | null;
  storage: string | null;
  confidence?: Record<string, string | null> | null;
  asset_id?: number | null;
}

export interface InvoiceImportRow {
  id: number;
  reference_no: string | null;
  file_id: number;
  status: 'READY_FOR_REVIEW' | 'NEEDS_MANUAL' | 'DUPLICATE' | 'REJECTED' | 'ASSETS_CREATED' | string;
  vendor_id: number | null;
  vendor_name: string | null;
  vendor_gstin: string | null;
  invoice_no: string | null;
  invoice_date: string | null;
  due_date: string | null;
  po_number: string | null;
  subtotal: string | null;
  cgst: string | null;
  sgst: string | null;
  igst: string | null;
  tax_total: string | null;
  grand_total: string | null;
  currency: string;
  extraction_method: string;
  extracted: {
    header?: Record<string, unknown>;
    lines?: Record<string, unknown>[];
    serials?: string[];
    /** Scans only: how sure the OCR engine was, overall and for each value read. */
    ocr?: { mean: number | null; scores?: Record<string, number> } | null;
  } | null;
  confidence: Record<string, string> | null;
  issues: InvoiceIssue[];
  uploaded_by: string | null;
  reviewed_by: string | null;
  approved_by: string | null;
  approved_at: string | null;
  rejected_reason: string | null;
  error: string | null;
  created_at: string;
  updated_at: string;
  items: InvoiceItem[];
  can_approve: boolean;
}

export interface AgentActivityEvent {
  id: number;
  action: string;
  created_at: string;
  actor_email: string | null;
  target: string | null;
  result: string;
  description: string;
  details: Record<string, unknown> | null;
  category?: string;
  severity?: string;
  title?: string | null;
}

export interface AgentActivityPage {
  items: AgentActivityEvent[];
  total: number;
  limit: number;
  offset: number;
}

export interface AgentProvisioningCode {
  id: number;
  public_id: string;
  asset_id: number;
  asset_code: string | null;
  code?: string | null;
  code_prefix: string;
  expires_at: string;
  used_at: string | null;
  revoked_at: string | null;
  created_by_email: string | null;
  note: string | null;
  created_at: string;
  status: string;
}
