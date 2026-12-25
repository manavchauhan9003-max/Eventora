import { api, API_V1_BASE_URL } from './client';
const API_ORIGIN = API_V1_BASE_URL.replace(/\/api\/v1\/?$/, '');

export function resolveBannerUrl(url: string | null | undefined): string {
  if (!url) return '';

  // Keep external image URLs unchanged.
  if (/^https?:\/\//i.test(url)) return url;

  // In production, send relative banner paths to the backend.
  // In local development, preserve the Vite proxy behavior.
  if (!API_ORIGIN) return url;

  return `${API_ORIGIN}${url.startsWith('/') ? '' : '/'}${url}`;
}
import type {
  CategoryRead,
  EventCreate,
  EventListParams,
  EventRead,
  EventReschedule,
  EventStatus,
  EventUpdate,
  Page,
  PublicEventRead,
} from '@/types/api';

export async function listCategories(): Promise<CategoryRead[]> {
  const { data } = await api.get<CategoryRead[]>('/categories');
  return data;
}

export async function listPublicEvents(params: EventListParams = {}): Promise<Page<PublicEventRead>> {
  const clean: Record<string, string | number> = {};
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') {
      clean[k] = v;
    }
  }
  const { data } = await api.get<Page<PublicEventRead>>('/events', { params: clean });
  return data;
}

export async function getEvent(eventId: number): Promise<EventRead> {
  const { data } = await api.get<EventRead>(`/events/${eventId}`);
  return data;
}

export async function listMyEvents(params: {
  page?: number;
  page_size?: number;
  status?: EventStatus;
}): Promise<Page<EventRead>> {
  const { data } = await api.get<Page<EventRead>>('/events/my-events', {
    params: {
      page: params.page ?? 1,
      page_size: params.page_size ?? 20,
      ...(params.status ? { status: params.status } : {}),
    },
  });
  return data;
}

export async function createEvent(payload: EventCreate): Promise<EventRead> {
  const { data } = await api.post<EventRead>('/events', payload);
  return data;
}

export async function updateEvent(eventId: number, payload: EventUpdate): Promise<EventRead> {
  const { data } = await api.patch<EventRead>(`/events/${eventId}`, payload);
  return data;
}

export async function updateEventBannerUrl(
  eventId: number,
  bannerImageUrl: string | null,
): Promise<EventRead> {
  const { data } = await api.patch<EventRead>(`/events/${eventId}/banner`, {
    banner_image_url: bannerImageUrl,
  });
  return data;
}

export async function uploadEventBanner(eventId: number, file: File): Promise<EventRead> {
  const formData = new FormData();
  formData.append('file', file);
  const { data } = await api.post<EventRead>(`/events/${eventId}/banner/upload`, formData);
  return data;
}

export async function deleteEvent(eventId: number): Promise<void> {
  await api.delete(`/events/${eventId}`);
}

export async function submitEvent(eventId: number): Promise<EventRead> {
  const { data } = await api.post<EventRead>(`/events/${eventId}/submit`);
  return data;
}

export async function cancelEvent(eventId: number): Promise<EventRead> {
  const { data } = await api.post<EventRead>(`/events/${eventId}/cancel`);
  return data;
}

export async function rescheduleEvent(eventId: number, payload: EventReschedule): Promise<EventRead> {
  const { data } = await api.post<EventRead>(`/events/${eventId}/reschedule`, payload);
  return data;
}
