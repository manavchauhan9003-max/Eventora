import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import {
  AlertTriangle,
  ArrowLeft,
  Calendar,
  CheckCircle2,
  Clock,
  CreditCard,
  Download,
  Eye,
  MapPin,
  QrCode,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import {
  cancelBooking,
  confirmFreeBooking,
  downloadBookingTicketsPdf,
  getBooking,
} from '@/api/bookings';
import { getEvent } from '@/api/events';
import { createPaymentOrder, verifyPayment } from '@/api/payments';
import { loadRazorpayScript } from '@/lib/razorpay';
import { useAuth } from '@/features/auth/AuthContext';
import { PdfPreviewModal } from '@/components/shared/PdfPreviewModal';
import { BentoGrid, BentoTile } from '@/components/ui/BentoGrid';
import { StatusBadge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { CardContent, CardHeader } from '@/components/ui/Card';
import { ErrorBanner, PageLoader } from '@/components/ui/Feedback';
import { Modal } from '@/components/ui/Modal';
import { ResponsiveDataView } from '@/components/ui/ResponsiveDataView';
import {
  cn,
  formatDateTime,
  formatEventDate,
  formatEventTime,
  formatINR,
} from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';

function HoldCountdown({
  expiresAt,
  createdAt,
  onExpire,
}: {
  expiresAt: string;
  createdAt: string;
  onExpire: () => void;
}) {
  const [remainingMs, setRemainingMs] = useState(() => new Date(expiresAt).getTime() - Date.now());
  const totalWindowMs = Math.max(
    60_000,
    new Date(expiresAt).getTime() - new Date(createdAt).getTime(),
  );

  useEffect(() => {
    const tick = () => {
      const next = new Date(expiresAt).getTime() - Date.now();
      setRemainingMs(next);
      if (next <= 0) onExpire();
    };
    tick();
    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, [expiresAt, onExpire]);

  if (remainingMs <= 0) {
    return (
      <div className="flex items-center gap-2.5 rounded-2xl border border-[#F9C6D0] bg-[#FFF1F3] px-4 py-3.5 text-sm font-medium text-[#991F38]">
        <Clock className="h-4 w-4 shrink-0" />
        <span>Hold window expired. Refresh to check booking status.</span>
      </div>
    );
  }

  const totalSec = Math.floor(remainingMs / 1000);
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  const urgent = totalSec < 180;
  const pct = Math.max(4, Math.min(100, (remainingMs / totalWindowMs) * 100));

  return (
    <div
      className={cn(
        'rounded-2xl border p-4 transition-colors',
        urgent
          ? 'border-[#F9C6D0] bg-[#FFF1F3] text-[#991F38]'
          : 'border-[#FDE6A8] bg-[#FFFBEB] text-[#925406]',
      )}
    >
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 min-w-0">
          <Clock className="h-4 w-4 shrink-0" />
          <span className="text-xs font-semibold sm:text-sm">
            Seats reserved — complete checkout before timer ends
          </span>
        </div>
        <span className="shrink-0 font-mono text-lg font-bold tabular-nums">
          {String(mins).padStart(2, '0')}:{String(secs).padStart(2, '0')}
        </span>
      </div>
      <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-black/10">
        <div
          className={cn(
            'h-full rounded-full transition-[width] duration-1000 ease-linear',
            urgent ? 'bg-[#C93654]' : 'bg-[#D97706]',
          )}
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

export function BookingDetailPage() {
  const { bookingId } = useParams();
  const id = Number(bookingId);
  const queryClient = useQueryClient();
  const { user } = useAuth();

  const [paymentBusy, setPaymentBusy] = useState(false);
  const [paymentNotice, setPaymentNotice] = useState<{
    tone: 'info' | 'success' | 'error';
    text: string;
  } | null>(null);
  const [cancelModalOpen, setCancelModalOpen] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);

  const bookingQuery = useQuery({
    queryKey: ['booking', id],
    queryFn: () => getBooking(id),
    enabled: Number.isFinite(id) && id > 0,
  });

  const booking = bookingQuery.data;

  const eventQuery = useQuery({
    queryKey: ['event', booking?.event_id],
    queryFn: () => getEvent(booking!.event_id),
    enabled: Boolean(booking?.event_id),
    staleTime: 5 * 60_000,
    retry: false,
  });

  const refreshBooking = useCallback(() => {
    queryClient.invalidateQueries({ queryKey: ['booking', id] });
    queryClient.invalidateQueries({ queryKey: ['my-bookings'] });
    queryClient.invalidateQueries({ queryKey: ['my-tickets'] });
  }, [queryClient, id]);

  const confirmFreeMutation = useMutation({
    mutationFn: () => confirmFreeBooking(id),
    onSuccess: () => {
      toast.success('Free booking confirmed! Your QR tickets are ready.');
      setPaymentNotice({
        tone: 'success',
        text: 'Booking confirmed. Your signed QR tickets have been issued!',
      });
      refreshBooking();
    },
    onError: (err) => toast.error(getErrorMessage(err)),
  });

  const cancelMutation = useMutation({
    mutationFn: () => cancelBooking(id),
    onSuccess: (updated) => {
      setCancelModalOpen(false);
      toast.success(
        updated.total_paise > 0 && booking?.status === 'confirmed'
          ? 'Booking cancelled. A full refund has been queued.'
          : 'Booking cancelled and seats released.',
      );
      refreshBooking();
    },
    onError: (err) => toast.error(getErrorMessage(err)),
  });

  const handlePayWithRazorpay = async () => {
    if (!booking) return;

    setPaymentBusy(true);
    setPaymentNotice(null);

    try {
      await loadRazorpayScript();
      if (!window.Razorpay) {
        throw new Error(
          'Unable to load Razorpay Checkout. Check your internet connection or ad blocker and try again.',
        );
      }

      const { order } = await createPaymentOrder(booking.id);

      const rzp = new window.Razorpay({
        key: order.razorpay_key_id,
        amount: order.amount_paise,
        currency: order.currency,
        name: 'Eventora',
        description: `Booking ${order.booking_reference}`,
        order_id: order.razorpay_order_id,
        prefill: user ? { name: user.full_name, email: user.email } : undefined,
        theme: { color: '#6D4AFF' },
        handler: async (response) => {
          setPaymentNotice({
            tone: 'info',
            text: 'Payment received by Razorpay. Verifying signature with Eventora server...',
          });
          try {
            const result = await verifyPayment({
              razorpay_order_id: response.razorpay_order_id,
              razorpay_payment_id: response.razorpay_payment_id,
              razorpay_signature: response.razorpay_signature,
            });
            if (result.kind === 'pending_capture') {
              setPaymentNotice({
                tone: 'info',
                text: result.message || 'Payment authorized and awaiting capture.',
              });
              toast.info('Payment authorized; confirmation will complete automatically.');
            } else {
              setPaymentNotice({
                tone: 'success',
                text: 'Payment verified! Your booking is confirmed and QR tickets are issued.',
              });
              toast.success('Payment confirmed! Your tickets are ready.');
            }
            refreshBooking();
          } catch (err) {
            const msg = getErrorMessage(err, 'Payment verification failed.');
            setPaymentNotice({ tone: 'error', text: msg });
            toast.error(msg);
            refreshBooking();
          } finally {
            setPaymentBusy(false);
          }
        },
        modal: {
          ondismiss: () => {
            setPaymentBusy(false);
            toast.info('Checkout closed. Your seats remain held until the timer expires.');
          },
        },
      });

      rzp.on('payment.failed', (resp) => {
        setPaymentBusy(false);
        const msg =
          resp.error?.description || 'Payment failed. You can retry before the hold expires.';
        setPaymentNotice({ tone: 'error', text: msg });
        toast.error(msg);
      });

      rzp.open();
    } catch (err) {
      setPaymentBusy(false);
      const msg = getErrorMessage(err, 'Unable to initialize payment order.');
      setPaymentNotice({ tone: 'error', text: msg });
      toast.error(msg);
    }
  };

  const loadBookingPdf = useCallback(() => downloadBookingTicketsPdf(id), [id]);

  if (bookingQuery.isLoading) {
    return <PageLoader label="Loading booking details..." />;
  }

  if (bookingQuery.isError || !booking) {
    return (
      <div className="mx-auto max-w-3xl px-4 py-12">
        <ErrorBanner message={getErrorMessage(bookingQuery.error, 'Booking not found.')} />
        <Link
          to="/my/bookings"
          className="mt-4 inline-flex items-center gap-2 text-sm font-medium text-[#6D4AFF]"
        >
          <ArrowLeft className="h-4 w-4" /> Back to My Bookings
        </Link>
      </div>
    );
  }

  const event = eventQuery.data;
  const isPending = booking.status === 'pending';
  const isConfirmed = booking.status === 'confirmed';
  const isFree = booking.total_paise === 0;
  const eventStarted = event ? new Date(event.start_datetime).getTime() <= Date.now() : false;
  const canCancel = isPending || (isConfirmed && !eventStarted);

  return (
    <div className="ambient-lavender min-h-[75vh]">
      <div className="mx-auto max-w-6xl px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
        <Link
          to="/my/bookings"
          className="mb-5 inline-flex items-center gap-1.5 rounded-full border border-[#E6E2EE] bg-white px-3 py-1.5 text-xs font-medium text-[#5B546D] shadow-[0_1px_2px_rgba(22,18,36,0.03)] transition-colors hover:border-[#D7CAFF] hover:text-[#161224]"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to My Bookings
        </Link>

        <BentoGrid>
          {/* Left 8 cols: Countdown, Event summary & Order line items */}
          <div className="space-y-5 lg:col-span-8 min-w-0">
            <BentoTile span={12} tabletFull>
              <CardHeader
                title={`Booking ${booking.reference}`}
                description={`Placed ${formatDateTime(booking.created_at)}`}
                action={<StatusBadge status={booking.status} className="px-3 py-1 text-xs" />}
              />
              <CardContent className="space-y-5">
                {isPending && (
                  <HoldCountdown
                    expiresAt={booking.expires_at}
                    createdAt={booking.created_at}
                    onExpire={refreshBooking}
                  />
                )}

                {paymentNotice && (
                  <div
                    className={cn(
                      'flex items-start gap-2.5 rounded-xl border px-4 py-3 text-sm',
                      paymentNotice.tone === 'success'
                        ? 'border-[#C6F0DF] bg-[#ECFDF5] text-[#0B6646]'
                        : paymentNotice.tone === 'error'
                          ? 'border-[#F9C6D0] bg-[#FFF1F3] text-[#991F38]'
                          : 'border-[#D7CAFF] bg-[#F6F3FF] text-[#4828D1]',
                    )}
                  >
                    {paymentNotice.tone === 'success' ? (
                      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
                    ) : paymentNotice.tone === 'error' ? (
                      <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
                    ) : (
                      <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" />
                    )}
                    <span>{paymentNotice.text}</span>
                  </div>
                )}

                {event && (
                  <div className="rounded-2xl border border-[#F1EEF6] bg-[#FAF9FC] p-4 sm:p-5">
                    <Link
                      to={`/events/${event.id}`}
                      className="font-display text-lg font-bold text-[#161224] transition-colors hover:text-[#6D4AFF]"
                    >
                      {event.title}
                    </Link>
                    <div className="mt-2.5 flex flex-wrap gap-x-5 gap-y-1.5 text-xs text-[#5B546D]">
                      <span className="inline-flex items-center gap-1.5">
                        <Calendar className="h-3.5 w-3.5 text-[#6D4AFF]" />
                        {formatEventDate(event.start_datetime, event.timezone)} ·{' '}
                        {formatEventTime(event.start_datetime, event.timezone)}
                      </span>
                      <span className="inline-flex items-center gap-1.5">
                        <MapPin className="h-3.5 w-3.5 text-[#847C99]" />
                        {event.venue_name}, {event.city}
                      </span>
                    </div>
                  </div>
                )}

                {/* Adaptive order summary */}
                <ResponsiveDataView
                  data={booking.items}
                  keyExtractor={(item) => item.ticket_type_id}
                  columns={[
                    {
                      key: 'type',
                      header: 'Ticket Tier',
                      render: (item) => (
                        <span className="font-semibold text-[#161224]">{item.ticket_type_name}</span>
                      ),
                    },
                    {
                      key: 'qty',
                      header: 'Qty',
                      align: 'right',
                      render: (item) => <span className="tabular-nums text-[#5B546D]">{item.quantity}</span>,
                    },
                    {
                      key: 'unit',
                      header: 'Unit Price',
                      align: 'right',
                      render: (item) => (
                        <span className="tabular-nums text-[#5B546D]">
                          {formatINR(item.unit_price_paise, { showFree: true })}
                        </span>
                      ),
                    },
                    {
                      key: 'sub',
                      header: 'Subtotal',
                      align: 'right',
                      render: (item) => (
                        <span className="font-bold tabular-nums text-[#161224]">
                          {formatINR(item.line_total_paise, { showFree: true })}
                        </span>
                      ),
                    },
                  ]}
                  renderMobileCard={(item) => (
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <p className="font-display text-sm font-bold text-[#161224]">
                          {item.ticket_type_name}
                        </p>
                        <p className="mt-0.5 text-xs text-[#5B546D] tabular-nums">
                          {item.quantity} × {formatINR(item.unit_price_paise, { showFree: true })}
                        </p>
                      </div>
                      <p className="font-display text-sm font-bold text-[#161224] tabular-nums">
                        {formatINR(item.line_total_paise, { showFree: true })}
                      </p>
                    </div>
                  )}
                />

                {/* Timeline footer */}
                <div className="flex flex-wrap gap-x-5 gap-y-1 border-t border-[#F1EEF6] pt-4 text-xs text-[#847C99]">
                  {isPending && <span>Hold expires: {formatDateTime(booking.expires_at)}</span>}
                  {booking.confirmed_at && (
                    <span>Confirmed: {formatDateTime(booking.confirmed_at)}</span>
                  )}
                  {booking.cancelled_at && (
                    <span>Cancelled: {formatDateTime(booking.cancelled_at)}</span>
                  )}
                  {booking.expired_at && <span>Expired: {formatDateTime(booking.expired_at)}</span>}
                </div>
              </CardContent>
            </BentoTile>
          </div>

          {/* Right 4 cols: Sticky Summary & Actions */}
          <div className="lg:col-span-4 min-w-0">
            <div className="bento-card p-5 sm:p-6 lg:sticky lg:top-20 space-y-5">
              <div>
                <p className="text-[11px] font-semibold uppercase tracking-wider text-[#847C99]">
                  Total Amount
                </p>
                <p className="mt-1 font-display text-3xl font-extrabold tracking-tight text-[#161224] tabular-nums">
                  {formatINR(booking.total_paise, { showFree: true })}
                </p>
                <p className="mt-1 text-xs text-[#5B546D]">
                  Reference: <span className="font-mono font-medium">{booking.reference}</span>
                </p>
              </div>

              <div className="space-y-2.5">
                {isPending && isFree && (
                  <Button
                    fullWidth
                    size="lg"
                    variant="success"
                    loading={confirmFreeMutation.isPending}
                    onClick={() => confirmFreeMutation.mutate()}
                  >
                    <CheckCircle2 className="h-4 w-4" />
                    Confirm Free Booking
                  </Button>
                )}

                {isPending && !isFree && (
                  <Button fullWidth size="lg" loading={paymentBusy} onClick={handlePayWithRazorpay}>
                    <CreditCard className="h-4 w-4" />
                    Pay {formatINR(booking.total_paise)} with Razorpay
                  </Button>
                )}

                {isConfirmed && (
                  <>
                    <Button fullWidth size="lg" onClick={() => setPreviewOpen(true)}>
                      <Eye className="h-4 w-4" />
                      Preview QR Tickets
                    </Button>
                    <Button fullWidth variant="outline" onClick={() => setPreviewOpen(true)}>
                      <Download className="h-4 w-4" />
                      Download All Tickets PDF
                    </Button>
                    <Link to={`/my/tickets?booking_id=${booking.id}`} className="block">
                      <Button fullWidth variant="soft">
                        <QrCode className="h-4 w-4" />
                        View Individual Passes
                      </Button>
                    </Link>
                  </>
                )}

                {canCancel && (
                  <Button
                    fullWidth
                    variant="outline"
                    className="text-[#C93654] border-[#F9C6D0] hover:bg-[#FFF1F3] hover:border-[#F2A0B0]"
                    onClick={() => setCancelModalOpen(true)}
                  >
                    Cancel Booking
                  </Button>
                )}
              </div>

              <div className="flex items-center justify-center gap-1.5 border-t border-[#F1EEF6] pt-4 text-[11px] text-[#847C99]">
                <ShieldCheck className="h-3.5 w-3.5 text-[#0F8A5F]" />
                <span>Server-verified payment &amp; refund safety</span>
              </div>
            </div>
          </div>
        </BentoGrid>
      </div>

      {/* Cancel bottom sheet / dialog */}
      <Modal
        open={cancelModalOpen}
        onClose={() => setCancelModalOpen(false)}
        title="Cancel this booking?"
        description={
          isConfirmed && !isFree
            ? 'Your booking will be cancelled, all QR tickets invalidated, and a full refund queued.'
            : 'Your reserved seats will be immediately released back to inventory.'
        }
        footer={
          <>
            <Button variant="outline" onClick={() => setCancelModalOpen(false)}>
              Keep booking
            </Button>
            <Button
              variant="danger"
              loading={cancelMutation.isPending}
              onClick={() => cancelMutation.mutate()}
            >
              Yes, cancel booking
            </Button>
          </>
        }
      >
        <div className="flex items-start gap-3 rounded-xl border border-[#FDE6A8] bg-[#FFFBEB] p-4 text-sm text-[#925406]">
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-[#B46A08]" />
          <p>
            This action cannot be undone. Reference:{' '}
            <strong className="font-mono">{booking.reference}</strong>
          </p>
        </div>
      </Modal>

      <PdfPreviewModal
        open={previewOpen}
        onClose={() => setPreviewOpen(false)}
        title={`Tickets — ${booking.reference}`}
        filename={`eventora-booking-${booking.reference}-tickets.pdf`}
        loadPdf={loadBookingPdf}
      />
    </div>
  );
}
