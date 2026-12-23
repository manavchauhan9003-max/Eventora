import { api } from './client';
import type {
  CheckInStatsRead,
  OrganizerTicketRead,
  Page,
  ScanLogRead,
  TicketDisplayStatus,
  TicketRead,
  TicketScanRead,
  TicketScanRequest,
} from '@/types/api';

// Customer endpoints
export async function listMyTickets(params: {
  page?: number;
  page_size?: number;
  booking_id?: number;
}): Promise<Page<TicketRead>> {
  const { data } = await api.get<Page<TicketRead>>('/tickets/me', {
    params: {
      page: params.page ?? 1,
      page_size: params.page_size ?? 20,
      ...(params.booking_id ? { booking_id: params.booking_id } : {}),
    },
  });
  return data;
}

export async function getMyTicket(ticketId: number): Promise<TicketRead> {
  const { data } = await api.get<TicketRead>(`/tickets/${ticketId}`);
  return data;
}

export async function downloadTicketPdf(ticketId: number): Promise<Blob> {
  const { data } = await api.get<Blob>(`/tickets/${ticketId}/download`, {
    responseType: 'blob',
  });
  return data;
}

export async function getTicketQrPng(ticketId: number): Promise<Blob> {
  const { data } = await api.get<Blob>(`/tickets/${ticketId}/qr`, {
    responseType: 'blob',
  });
  return data;
}

// Staff (organizer / admin) check-in endpoints
export async function validateTicketQr(payload: TicketScanRequest): Promise<TicketScanRead> {
  const { data } = await api.post<TicketScanRead>('/tickets/validate', payload);
  return data;
}

export async function checkInTicketQr(payload: TicketScanRequest): Promise<TicketScanRead> {
  const { data } = await api.post<TicketScanRead>('/tickets/check-in', payload);
  return data;
}

// Staff (organizer / admin) event ticket reporting
export async function listEventTickets(
  eventId: number,
  params: { page?: number; page_size?: number; status?: TicketDisplayStatus },
): Promise<Page<OrganizerTicketRead>> {
  const { data } = await api.get<Page<OrganizerTicketRead>>(`/events/${eventId}/tickets`, {
    params: {
      page: params.page ?? 1,
      page_size: params.page_size ?? 20,
      ...(params.status ? { status: params.status } : {}),
    },
  });
  return data;
}

export async function getEventCheckInStats(eventId: number): Promise<CheckInStatsRead> {
  const { data } = await api.get<CheckInStatsRead>(`/events/${eventId}/check-in-stats`);
  return data;
}

export async function listEventCheckIns(
  eventId: number,
  page = 1,
  page_size = 20,
): Promise<Page<ScanLogRead>> {
  const { data } = await api.get<Page<ScanLogRead>>(`/events/${eventId}/check-ins`, {
    params: { page, page_size },
  });
  return data;
}
