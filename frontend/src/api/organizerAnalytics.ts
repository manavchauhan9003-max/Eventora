import { api } from './client';
import type {
  AnalyticsQuery,
  BookingReport,
  CheckInReport,
  EventPerformance,
  Overview,
  Page,
  RevenueReport,
  TicketSales,
} from '@/types/api';

function cleanParams(params: AnalyticsQuery): Record<string, string | number> {
  const out: Record<string, string | number> = {};
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') out[k] = v;
  }
  return out;
}

export async function getOrganizerOverview(params: AnalyticsQuery): Promise<Overview> {
  const { data } = await api.get<Overview>('/organizer/analytics/overview', {
    params: cleanParams(params),
  });
  return data;
}

export async function getOrganizerRevenue(params: AnalyticsQuery): Promise<RevenueReport> {
  const { data } = await api.get<RevenueReport>('/organizer/analytics/revenue', {
    params: cleanParams(params),
  });
  return data;
}

export async function getOrganizerBookings(params: AnalyticsQuery): Promise<BookingReport> {
  const { data } = await api.get<BookingReport>('/organizer/analytics/bookings', {
    params: cleanParams(params),
  });
  return data;
}

export async function getOrganizerEventsPerf(
  page = 1,
  page_size = 20,
): Promise<Page<EventPerformance>> {
  const { data } = await api.get<Page<EventPerformance>>('/organizer/analytics/events', {
    params: { page, page_size },
  });
  return data;
}

export async function getOrganizerTicketSales(params: AnalyticsQuery): Promise<Page<TicketSales>> {
  const { data } = await api.get<Page<TicketSales>>('/organizer/analytics/ticket-sales', {
    params: cleanParams(params),
  });
  return data;
}

export async function getOrganizerCheckIns(params: AnalyticsQuery): Promise<CheckInReport> {
  const { data } = await api.get<CheckInReport>('/organizer/analytics/check-ins', {
    params: cleanParams(params),
  });
  return data;
}
