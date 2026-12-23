import { api } from './client';
import type { PaymentOrderRead, PaymentVerifyRead, PaymentVerifyRequest } from '@/types/api';

export async function createPaymentOrder(
  bookingId: number,
): Promise<{ order: PaymentOrderRead; replayed: boolean }> {
  const response = await api.post<PaymentOrderRead>(`/bookings/${bookingId}/payments`);
  return {
    order: response.data,
    replayed: response.status === 200,
  };
}

export interface VerifyPaymentResult {
  kind: 'confirmed' | 'pending_capture';
  data?: PaymentVerifyRead;
  message?: string;
}

export async function verifyPayment(payload: PaymentVerifyRequest): Promise<VerifyPaymentResult> {
  const response = await api.post<PaymentVerifyRead | { detail: string }>('/payments/verify', payload);
  if (response.status === 202) {
    const body = response.data as { detail?: string };
    return {
      kind: 'pending_capture',
      message: body.detail || 'Payment authorized; the booking confirms automatically once captured.',
    };
  }
  return {
    kind: 'confirmed',
    data: response.data as PaymentVerifyRead,
  };
}
