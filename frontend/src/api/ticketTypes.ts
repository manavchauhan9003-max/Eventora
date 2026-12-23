import { api } from './client';
import type {
  OrganizerTicketTypeRead,
  PublicTicketTypeRead,
  TicketTypeCreate,
  TicketTypeUpdate,
} from '@/types/api';

export async function listPublicTicketTypes(eventId: number): Promise<PublicTicketTypeRead[]> {
  const { data } = await api.get<PublicTicketTypeRead[]>(`/events/${eventId}/ticket-types`);
  return data;
}

export async function listOrganizerTicketTypes(eventId: number): Promise<OrganizerTicketTypeRead[]> {
  const { data } = await api.get<OrganizerTicketTypeRead[]>(`/events/${eventId}/ticket-types/manage`);
  return data;
}

export async function createTicketType(
  eventId: number,
  payload: TicketTypeCreate,
): Promise<OrganizerTicketTypeRead> {
  const { data } = await api.post<OrganizerTicketTypeRead>(`/events/${eventId}/ticket-types`, payload);
  return data;
}

export async function updateTicketType(
  ticketTypeId: number,
  payload: TicketTypeUpdate,
): Promise<OrganizerTicketTypeRead> {
  const { data } = await api.patch<OrganizerTicketTypeRead>(`/ticket-types/${ticketTypeId}`, payload);
  return data;
}
