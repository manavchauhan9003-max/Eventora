import { api } from './client';
import type {
  AdminEventRead,
  AdminEventReport,
  AdminOverview,
  AdminRevenueReport,
  AdminTicketStatsRead,
  AdminUserReport,
  AnalyticsQuery,
  BookingReport,
  CategoryRead,
  CategoryWrite,
  EventStatus,
  Page,
  RefundRead,
  RefundStatus,
  RoleUpdate,
  SystemStatus,
  UserRead,
} from '@/types/api';

function cleanParams(params: AnalyticsQuery): Record<string, string | number> {
  const out: Record<string, string | number> = {};
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') out[k] = v;
  }
  return out;
}

// Users
export async function listAdminUsers(params: {
  q?: string;
  role?: 'customer' | 'organizer' | 'admin';
  page?: number;
  page_size?: number;
}): Promise<Page<UserRead>> {
  const { data } = await api.get<Page<UserRead>>('/admin/users', {
    params: {
      page: params.page ?? 1,
      page_size: params.page_size ?? 20,
      ...(params.q ? { q: params.q } : {}),
      ...(params.role ? { role: params.role } : {}),
    },
  });
  return data;
}

export async function updateUserRole(userId: number, payload: RoleUpdate): Promise<UserRead> {
  const { data } = await api.patch<UserRead>(`/admin/users/${userId}/role`, payload);
  return data;
}

// Categories
export async function createCategory(payload: CategoryWrite): Promise<CategoryRead> {
  const { data } = await api.post<CategoryRead>('/admin/categories', payload);
  return data;
}

export async function renameCategory(categoryId: number, payload: CategoryWrite): Promise<CategoryRead> {
  const { data } = await api.patch<CategoryRead>(`/admin/categories/${categoryId}`, payload);
  return data;
}

// Event moderation
export async function listAdminEvents(params: {
  page?: number;
  page_size?: number;
  status?: EventStatus;
}): Promise<Page<AdminEventRead>> {
  const { data } = await api.get<Page<AdminEventRead>>('/admin/events', {
    params: {
      page: params.page ?? 1,
      page_size: params.page_size ?? 20,
      ...(params.status ? { status: params.status } : {}),
    },
  });
  return data;
}

export async function listPendingEvents(page = 1, page_size = 20): Promise<Page<AdminEventRead>> {
  const { data } = await api.get<Page<AdminEventRead>>('/admin/events/pending', {
    params: { page, page_size },
  });
  return data;
}

export async function approveEvent(eventId: number): Promise<AdminEventRead> {
  const { data } = await api.post<AdminEventRead>(`/admin/events/${eventId}/approve`);
  return data;
}

export async function rejectEvent(eventId: number, reason: string): Promise<AdminEventRead> {
  const { data } = await api.post<AdminEventRead>(`/admin/events/${eventId}/reject`, { reason });
  return data;
}

// Refunds
export async function listAdminRefunds(params: {
  page?: number;
  page_size?: number;
  status?: RefundStatus;
}): Promise<Page<RefundRead>> {
  const { data } = await api.get<Page<RefundRead>>('/admin/refunds', {
    params: {
      page: params.page ?? 1,
      page_size: params.page_size ?? 20,
      ...(params.status ? { status: params.status } : {}),
    },
  });
  return data;
}

// Tickets
export async function getAdminTicketStats(): Promise<AdminTicketStatsRead> {
  const { data } = await api.get<AdminTicketStatsRead>('/admin/tickets/stats');
  return data;
}

// Analytics
export async function getAdminOverview(params: AnalyticsQuery): Promise<AdminOverview> {
  const { data } = await api.get<AdminOverview>('/admin/analytics/overview', {
    params: cleanParams(params),
  });
  return data;
}

export async function getAdminUsersAnalytics(params: AnalyticsQuery): Promise<AdminUserReport> {
  const { data } = await api.get<AdminUserReport>('/admin/analytics/users', {
    params: cleanParams(params),
  });
  return data;
}

export async function getAdminEventsAnalytics(
  page = 1,
  page_size = 20,
): Promise<AdminEventReport> {
  const { data } = await api.get<AdminEventReport>('/admin/analytics/events', {
    params: { page, page_size },
  });
  return data;
}

export async function getAdminRevenueAnalytics(params: AnalyticsQuery): Promise<AdminRevenueReport> {
  const { data } = await api.get<AdminRevenueReport>('/admin/analytics/revenue', {
    params: cleanParams(params),
  });
  return data;
}

export async function getAdminBookingsAnalytics(params: AnalyticsQuery): Promise<BookingReport> {
  const { data } = await api.get<BookingReport>('/admin/analytics/bookings', {
    params: cleanParams(params),
  });
  return data;
}

// System status (generous timeout because dead-Redis diagnostics can take ~52s on Windows)
export async function getSystemStatus(): Promise<SystemStatus> {
  const { data } = await api.get<SystemStatus>('/admin/system/status', { timeout: 65_000 });
  return data;
}
