import { api } from './client';
import type { BookingCreate, BookingRead, Page } from '@/types/api';

export async function createBooking(
  payload: BookingCreate,
  idempotencyKey?: string,
): Promise<{ booking: BookingRead; replayed: boolean }> {
  const headers = idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : undefined;
  const response = await api.post<BookingRead>('/bookings', payload, { headers });
  return {
    booking: response.data,
    replayed: response.headers['idempotent-replay'] === 'true',
  };
}

export async function listMyBookings(page = 1, page_size = 20): Promise<Page<BookingRead>> {
  const { data } = await api.get<Page<BookingRead>>('/bookings', { params: { page, page_size } });
  return data;
}

export async function getBooking(bookingId: number): Promise<BookingRead> {
  const { data } = await api.get<BookingRead>(`/bookings/${bookingId}`);
  return data;
}

export async function cancelBooking(bookingId: number): Promise<BookingRead> {
  const { data } = await api.post<BookingRead>(`/bookings/${bookingId}/cancel`);
  return data;
}

export async function confirmFreeBooking(bookingId: number): Promise<BookingRead> {
  const { data } = await api.post<BookingRead>(`/bookings/${bookingId}/confirm-free`);
  return data;
}

export async function downloadBookingTicketsPdf(bookingId: number): Promise<Blob> {
  const { data } = await api.get<Blob>(`/bookings/${bookingId}/tickets/download`, {
    responseType: 'blob',
  });
  return data;
}
