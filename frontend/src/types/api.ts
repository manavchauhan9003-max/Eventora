// Exact TypeScript mirrors of Eventora backend Pydantic schemas (app/schemas/*.py)

export type UserRole = 'customer' | 'organizer' | 'admin';

export type EventStatus =
  | 'draft'
  | 'pending_approval'
  | 'published'
  | 'rejected'
  | 'cancelled'
  | 'completed';

export type BookingStatus = 'pending' | 'confirmed' | 'cancelled' | 'expired';

export type PaymentStatus =
  | 'initiated'
  | 'created'
  | 'captured'
  | 'refunded'
  | 'failed'
  | 'cancelled';

export type RefundStatus = 'pending' | 'processed' | 'failed';
export type RefundReason = 'customer_cancel' | 'event_cancelled' | 'late_payment';

export type TicketDisplayStatus = 'valid' | 'checked_in' | 'cancelled' | 'expired';

export type ScanResult =
  | 'checked_in'
  | 'already_checked_in'
  | 'cancelled'
  | 'expired'
  | 'event_mismatch'
  | 'unauthorized'
  | 'invalid';

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

// ---------- Auth & Users ----------
export interface RegisterRequest {
  full_name: string;
  email: string;
  password: string;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: 'bearer';
  expires_in: number;
}

export interface UserRead {
  id: number;
  full_name: string;
  email: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
}

export interface AuthUserRead extends UserRead {
  has_password: boolean;
}

export interface RoleUpdate {
  role: Exclude<UserRole, 'admin'>;
}

// ---------- Categories ----------
export interface CategoryRead {
  id: number;
  name: string;
  slug: string;
}

export interface CategoryWrite {
  name: string;
}

// ---------- Events ----------
export interface PublicEventRead {
  id: number;
  category: CategoryRead;
  title: string;
  slug: string;
  description: string;
  venue_name: string;
  address: string;
  city: string;
  state: string;
  country: string;
  start_datetime: string;
  end_datetime: string;
  banner_image_url: string | null;
  status: EventStatus;
  published_at: string | null;
  created_at: string;
  updated_at: string;
  timezone: string;
}

export interface EventRead extends PublicEventRead {
  organizer_id: number;
  rejection_reason: string | null;
  submitted_at: string | null;
}

export interface AdminEventRead extends EventRead {
  reviewed_by_id: number | null;
  reviewed_at: string | null;
}

export interface EventCreate {
  title: string;
  description: string;
  category_id: number;
  venue_name: string;
  address: string;
  city: string;
  state: string;
  country: string;
  start_datetime: string;
  end_datetime: string;
  banner_image_url?: string | null;
  timezone?: string;
}

export interface EventUpdate {
  title?: string;
  description?: string;
  category_id?: number;
  venue_name?: string;
  address?: string;
  city?: string;
  state?: string;
  country?: string;
  start_datetime?: string;
  end_datetime?: string;
  banner_image_url?: string | null;
  timezone?: string;
}

export interface EventReschedule {
  start_datetime: string;
  end_datetime: string;
}

export interface RejectRequest {
  reason: string;
}

export interface EventListParams {
  q?: string;
  category_id?: number;
  city?: string;
  date_from?: string;
  date_to?: string;
  sort_by?: 'start_datetime' | 'created_at';
  order?: 'asc' | 'desc';
  page?: number;
  page_size?: number;
}

// ---------- Ticket Types ----------
export interface PublicTicketTypeRead {
  id: number;
  event_id: number;
  name: string;
  description: string | null;
  price_paise: number;
  quantity_available: number;
  sale_starts_at: string | null;
  sale_ends_at: string | null;
  on_sale: boolean;
}

export interface OrganizerTicketTypeRead extends PublicTicketTypeRead {
  quantity_total: number;
  quantity_reserved: number;
  quantity_sold: number;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface TicketTypeCreate {
  name: string;
  description?: string | null;
  price_paise: number;
  quantity_total: number;
  sale_starts_at?: string | null;
  sale_ends_at?: string | null;
}

export interface TicketTypeUpdate {
  name?: string;
  description?: string | null;
  price_paise?: number;
  quantity_total?: number;
  sale_starts_at?: string | null;
  sale_ends_at?: string | null;
  is_active?: boolean;
}

// ---------- Bookings ----------
export interface BookingItemCreate {
  ticket_type_id: number;
  quantity: number;
}

export interface BookingCreate {
  items: BookingItemCreate[];
}

export interface BookingItemRead {
  ticket_type_id: number;
  ticket_type_name: string;
  quantity: number;
  unit_price_paise: number;
  line_total_paise: number;
}

export interface BookingRead {
  id: number;
  reference: string;
  event_id: number;
  status: BookingStatus;
  total_paise: number;
  expires_at: string;
  confirmed_at: string | null;
  cancelled_at: string | null;
  expired_at: string | null;
  created_at: string;
  items: BookingItemRead[];
}

// ---------- Payments & Refunds ----------
export interface PaymentOrderRead {
  payment_id: number;
  booking_id: number;
  booking_reference: string;
  status: PaymentStatus;
  amount_paise: number;
  currency: string;
  razorpay_key_id: string;
  razorpay_order_id: string;
  hold_expires_at: string;
}

export interface PaymentVerifyRequest {
  razorpay_order_id: string;
  razorpay_payment_id: string;
  razorpay_signature: string;
}

export interface PaymentVerifyRead {
  payment_id: number;
  booking_id: number;
  booking_reference: string;
  payment_status: PaymentStatus;
  booking_status: BookingStatus;
}

export interface RefundRead {
  id: number;
  payment_id: number;
  amount_paise: number;
  reason: RefundReason;
  status: RefundStatus;
  provider_refund_id: string | null;
  failure_reason: string | null;
  attempts: number;
  created_at: string;
  processed_at: string | null;
}

// ---------- Tickets & Check-in ----------
export interface TicketEventSummary {
  id: number;
  title: string;
  venue_name: string;
  city: string;
  start_datetime: string;
  end_datetime: string;
}

export interface TicketRead {
  id: number;
  ticket_code: string;
  booking_id: number;
  booking_reference: string;
  status: TicketDisplayStatus;
  ticket_type_id: number;
  ticket_type_name: string;
  event: TicketEventSummary;
  issued_at: string;
  checked_in_at: string | null;
}

export interface TicketScanRequest {
  qr_token: string;
  event_id?: number | null;
}

export interface TicketScanRead {
  result: 'valid' | 'checked_in';
  ticket_code: string;
  ticket_type_name: string;
  event_id: number;
  event_title: string;
  status: TicketDisplayStatus;
  checked_in_at: string | null;
}

export interface OrganizerTicketRead {
  id: number;
  ticket_code: string;
  sequence_no: number;
  status: TicketDisplayStatus;
  ticket_type_id: number;
  ticket_type_name: string;
  issued_at: string;
  checked_in_at: string | null;
}

export interface TicketTypeStatsRead {
  ticket_type_id: number;
  ticket_type_name: string;
  issued: number;
  checked_in: number;
}

export interface CheckInStatsRead {
  event_id: number;
  total_tickets: number;
  valid: number;
  checked_in: number;
  cancelled: number;
  expired: number;
  attendance_rate: number;
  by_ticket_type: TicketTypeStatsRead[];
}

export interface ScanLogRead {
  id: number;
  ticket_id: number | null;
  ticket_code: string | null;
  result: ScanResult;
  scanned_by_id: number;
  scanned_by_name: string;
  scanned_at: string;
}

export interface AdminTicketStatsRead {
  total_tickets: number;
  valid: number;
  checked_in: number;
  cancelled: number;
  expired: number;
  scans_by_result: Record<string, number>;
}

// ---------- Analytics ----------
export interface AnalyticsQuery {
  date_from?: string;
  date_to?: string;
  timezone?: string;
  event_id?: number;
  group_by?: 'day' | 'month';
  limit?: number;
  page?: number;
  page_size?: number;
}

export interface Money {
  gross_paise: number;
  refunded_paise: number;
  net_paise: number;
}

export interface Overview {
  total_events: number;
  published_events: number;
  total_bookings: number;
  confirmed_bookings: number;
  tickets_sold: number;
  revenue: Money;
  pending_refunds_paise: number;
}

export interface MoneyPoint extends Money {
  period: string;
}

export interface EventMoney extends Money {
  event_id: number;
  title: string;
}

export interface TicketTypeMoney extends Money {
  ticket_type_id: number;
  name: string;
  event_id: number;
}

export interface RevenueReport {
  date_from: string;
  date_to: string;
  totals: Money;
  trend: MoneyPoint[];
  by_event: EventMoney[];
  by_ticket_type: TicketTypeMoney[];
}

export interface BookingPoint {
  period: string;
  created: number;
  confirmed: number;
  cancelled: number;
  expired: number;
}

export interface BookingReport {
  date_from: string;
  date_to: string;
  total: number;
  pending: number;
  confirmed: number;
  cancelled: number;
  expired: number;
  conversion_percent: number | null;
  trend: BookingPoint[];
}

export interface EventPerformance {
  event_id: number;
  title: string;
  status: EventStatus;
  start_datetime: string;
  tickets_sold: number;
  tickets_available: number;
  checked_in: number;
  net_revenue_paise: number;
}

export interface TicketSales {
  ticket_type_id: number;
  name: string;
  event_id: number;
  event_title: string;
  quantity_total: number;
  sold: number;
  reserved: number;
  available: number;
}

export interface CheckInFigures {
  issued: number;
  checked_in: number;
  not_checked_in: number;
  check_in_percent: number | null;
}

export interface EventCheckIns extends CheckInFigures {
  event_id: number;
  title: string;
}

export interface CheckInReport {
  totals: CheckInFigures;
  items: EventCheckIns[];
  total: number;
  page: number;
  page_size: number;
}

export interface Volume {
  count: number;
  amount_paise: number;
}

export interface UserCounts {
  total: number;
  active: number;
  inactive: number;
  by_role: Record<string, number>;
}

export interface CountPoint {
  period: string;
  count: number;
}

export interface AdminOverview {
  users: UserCounts;
  events_by_status: Record<string, number>;
  total_bookings: number;
  confirmed_bookings: number;
  cancelled_bookings: number;
  tickets_sold: number;
  payments: Volume;
  refunds: Volume;
  revenue: Money;
  check_ins: CheckInFigures;
}

export interface AdminUserReport extends UserCounts {
  date_from: string;
  date_to: string;
  registrations: CountPoint[];
}

export interface AdminEventReport {
  by_status: Record<string, number>;
  items: EventPerformance[];
  total: number;
  page: number;
  page_size: number;
}

export interface AdminRevenueReport extends RevenueReport {
  payments: Volume;
  refunds: Volume;
}

// ---------- Admin System ----------
export interface BackgroundJobsStatus {
  status: string;
  heartbeat_age_seconds: number | null;
}

export interface OutboxStatus {
  pending: number;
  overdue: number;
  failed: number;
  oldest_pending_age_seconds: number | null;
}

export interface SystemStatus {
  database: string;
  redis: string;
  background_jobs: BackgroundJobsStatus;
  email_outbox: OutboxStatus;
}
