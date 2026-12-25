import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import {
  ArrowLeft,
  Calendar,
  Clock,
  Globe,
  Info,
  MapPin,
  Minus,
  Plus,
  ShieldCheck,
  Ticket,
} from 'lucide-react';
import { getEvent, resolveBannerUrl } from '@/api/events';
import { listPublicTicketTypes } from '@/api/ticketTypes';
import { createBooking } from '@/api/bookings';
import { useAuth } from '@/features/auth/AuthContext';
import { EventBannerFallback } from '@/components/shared/EventCard';
import { Badge, StatusBadge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { ErrorBanner, PageLoader } from '@/components/ui/Feedback';
import { cn, formatDateTime, formatEventDate, formatEventTime, formatINR } from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';
import { generateIdempotencyKey } from '@/lib/idempotency';

const MAX_QTY_PER_ITEM = 10;

export function EventDetailPage() {
  const { eventId } = useParams();
  const id = Number(eventId);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { user, isAuthenticated } = useAuth();
  const ticketSectionRef = useRef<HTMLDivElement>(null);

  const [quantities, setQuantities] = useState<Record<number, number>>({});
  const [bannerFailed, setBannerFailed] = useState(false);
  const [idempotencyKey, setIdempotencyKey] = useState<string>(() => generateIdempotencyKey());

  const eventQuery = useQuery({
    queryKey: ['event', id],
    queryFn: () => getEvent(id),
    enabled: Number.isFinite(id) && id > 0,
  });

  useEffect(() => {
    setBannerFailed(false);
  }, [eventQuery.data?.banner_image_url]);

  const ticketTypesQuery = useQuery({
    queryKey: ['event-ticket-types', id],
    queryFn: () => listPublicTicketTypes(id),
    enabled: Number.isFinite(id) && id > 0,
  });

  const bookingMutation = useMutation({
    mutationFn: async () => {
      const items = Object.entries(quantities)
        .filter(([, qty]) => qty > 0)
        .map(([ticketTypeId, quantity]) => ({
          ticket_type_id: Number(ticketTypeId),
          quantity,
        }));
      return createBooking({ items }, idempotencyKey);
    },
    onSuccess: ({ booking }) => {
      queryClient.invalidateQueries({ queryKey: ['event-ticket-types', id] });
      queryClient.invalidateQueries({ queryKey: ['my-bookings'] });
      toast.success(`Seats held! Booking ${booking.reference} created.`);
      navigate(`/my/bookings/${booking.id}`);
    },
    onError: (err) => {
      toast.error(getErrorMessage(err, 'Could not hold tickets.'));
      ticketTypesQuery.refetch();
      setIdempotencyKey(generateIdempotencyKey());
    },
  });

  const ticketTypes = ticketTypesQuery.data ?? [];

  const selection = useMemo(() => {
    let count = 0;
    let totalPaise = 0;
    let lowestPaise: number | null = null;
    for (const tt of ticketTypes) {
      const qty = quantities[tt.id] || 0;
      count += qty;
      totalPaise += qty * tt.price_paise;
      if (tt.on_sale && tt.quantity_available > 0) {
        lowestPaise = lowestPaise === null ? tt.price_paise : Math.min(lowestPaise, tt.price_paise);
      }
    }
    return { count, totalPaise, lowestPaise };
  }, [ticketTypes, quantities]);

  const setQty = (ticketTypeId: number, next: number, maxAvailable: number) => {
    const capped = Math.max(0, Math.min(next, maxAvailable, MAX_QTY_PER_ITEM));
    setQuantities((prev) => ({ ...prev, [ticketTypeId]: capped }));
    setIdempotencyKey(generateIdempotencyKey());
  };

  if (eventQuery.isLoading) {
    return <PageLoader label="Loading event details..." />;
  }

  if (eventQuery.isError || !eventQuery.data) {
    return (
      <div className="mx-auto max-w-4xl px-4 py-12">
        <ErrorBanner message={getErrorMessage(eventQuery.error, 'Event not found or unavailable.')} />
        <Link
          to="/events"
          className="mt-4 inline-flex items-center gap-2 text-sm font-medium text-[#6D4AFF]"
        >
          <ArrowLeft className="h-4 w-4" /> Back to all events
        </Link>
      </div>
    );
  }

  const event = eventQuery.data;
  const isPublished = event.status === 'published';
  const hasEnded = new Date(event.end_datetime).getTime() <= Date.now();
  const isCustomer = user?.role === 'customer';

  const handlePrimaryCta = () => {
    if (!isAuthenticated) {
      navigate('/login', { state: { from: { pathname: `/events/${event.id}` } } });
      return;
    }
    if (selection.count === 0) {
      ticketSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
      return;
    }
    if (isCustomer && isPublished && !hasEnded) {
      bookingMutation.mutate();
    }
  };

  return (
    <div className="ambient-lavender pb-24 lg:pb-12">
      <div className="mx-auto max-w-7xl px-4 pt-5 sm:px-6 sm:pt-7 lg:px-8">
        <Link
          to="/events"
          className="mb-5 inline-flex items-center gap-1.5 rounded-full border border-[#E6E2EE] bg-white px-3 py-1.5 text-xs font-medium text-[#5B546D] shadow-[0_1px_2px_rgba(22,18,36,0.03)] transition-colors hover:border-[#D7CAFF] hover:text-[#161224]"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to events
        </Link>

        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12 lg:gap-8">
          {/* Left: Media + Editorial Bento details */}
          <div className="space-y-5 lg:col-span-8 min-w-0">
            <div className="bento-card overflow-hidden">
              <div className="relative aspect-[16/9] w-full bg-[#F3F1F7]">
                {event.banner_image_url && !bannerFailed ? (
                  <img
                    src={resolveBannerUrl(event.banner_image_url)}
                    alt={event.title}
                    className="h-full w-full object-cover"
                    onError={() => setBannerFailed(true)}
                  />
                ) : (
                  <EventBannerFallback
                    title={event.title}
                    category={event.category.name}
                    featured
                  />
                )}
              </div>

              <div className="p-5 sm:p-8">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="indigo">{event.category.name}</Badge>
                  {event.status !== 'published' && <StatusBadge status={event.status} />}
                  {hasEnded && <Badge tone="slate">Ended</Badge>}
                </div>

                <h1 className="mt-3 font-display text-2xl font-extrabold tracking-tight text-[#161224] sm:text-4xl">
                  {event.title}
                </h1>

                {/* Bento Event Meta Strip */}
                <div className="mt-6 grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <div className="rounded-2xl border border-[#F1EEF6] bg-[#FAF9FC] p-4">
                    <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider text-[#847C99]">
                      <Calendar className="h-3.5 w-3.5 text-[#6D4AFF]" />
                      Date &amp; Time
                    </div>
                    <p className="mt-2 text-sm font-semibold text-[#161224]">
                      {formatEventDate(event.start_datetime, event.timezone)}
                    </p>
                    <p className="mt-0.5 text-xs text-[#5B546D]">
                      {formatEventTime(event.start_datetime, event.timezone)} –{' '}
                      {formatEventTime(event.end_datetime, event.timezone)}
                    </p>
                  </div>

                  <div className="rounded-2xl border border-[#F1EEF6] bg-[#FAF9FC] p-4">
                    <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider text-[#847C99]">
                      <MapPin className="h-3.5 w-3.5 text-[#6D4AFF]" />
                      Venue
                    </div>
                    <p className="mt-2 text-sm font-semibold text-[#161224]">{event.venue_name}</p>
                    <p className="mt-0.5 text-xs text-[#5B546D] break-words">
                      {event.address}, {event.city}, {event.state}
                    </p>
                  </div>

                  <div className="rounded-2xl border border-[#F1EEF6] bg-[#FAF9FC] p-4">
                    <div className="flex items-center gap-2 text-[11px] font-semibold uppercase tracking-wider text-[#847C99]">
                      <Globe className="h-3.5 w-3.5 text-[#6D4AFF]" />
                      Region
                    </div>
                    <p className="mt-2 text-sm font-semibold text-[#161224]">{event.country}</p>
                    <p className="mt-0.5 text-xs text-[#5B546D]">{event.timezone}</p>
                  </div>
                </div>

                <div className="mt-7 border-t border-[#F1EEF6] pt-6">
                  <h2 className="font-display text-lg font-bold text-[#161224]">About this event</h2>
                  <p className="mt-2.5 whitespace-pre-line text-sm leading-relaxed text-[#5B546D] sm:text-[15px]">
                    {event.description}
                  </p>
                </div>
              </div>
            </div>
          </div>

          {/* Right: Ticket Selector (sticky on laptop/desktop) */}
          <div ref={ticketSectionRef} className="scroll-mt-20 lg:col-span-4">
            <div className="lg:sticky lg:top-20">
              <Card>
                <CardHeader
                  title="Select Tickets"
                  description={
                    isPublished && !hasEnded
                      ? 'Seats are held temporarily during checkout.'
                      : 'Current ticket availability'
                  }
                  action={
                    <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#F1ECFF] text-[#6D4AFF]">
                      <Ticket className="h-4 w-4" />
                    </span>
                  }
                />
                <CardContent className="space-y-3.5">
                  {ticketTypesQuery.isLoading ? (
                    <p className="text-sm text-[#847C99]">Loading ticket tiers...</p>
                  ) : ticketTypes.length === 0 ? (
                    <div className="rounded-xl bg-[#FAF9FC] p-5 text-center text-sm text-[#5B546D] border border-dashed border-[#E6E2EE]">
                      No ticket tiers are currently listed for this event.
                    </div>
                  ) : (
                    ticketTypes.map((tt) => {
                      const qty = quantities[tt.id] || 0;
                      const soldOut = tt.quantity_available <= 0;
                      const canBuy = isPublished && !hasEnded && tt.on_sale && !soldOut;

                      return (
                        <div
                          key={tt.id}
                          className={cn(
                            'rounded-2xl border p-4 transition-all duration-150',
                            qty > 0
                              ? 'border-[#B9A4FF] bg-[#F6F3FF]'
                              : 'border-[#E6E2EE] bg-white hover:border-[#D7CAFF]',
                          )}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div className="min-w-0">
                              <p className="font-display text-sm font-bold text-[#161224]">
                                {tt.name}
                              </p>
                              {tt.description && (
                                <p className="mt-0.5 text-xs text-[#5B546D]">{tt.description}</p>
                              )}
                            </div>
                            <p className="shrink-0 font-display text-base font-bold text-[#161224] tabular-nums">
                              {formatINR(tt.price_paise, { showFree: true })}
                            </p>
                          </div>

                          <div className="mt-3 flex items-center justify-between gap-2">
                            <div className="text-xs">
                              {soldOut ? (
                                <Badge tone="rose">Sold out</Badge>
                              ) : !tt.on_sale ? (
                                <Badge tone="amber">Not on sale</Badge>
                              ) : (
                                <span className="font-semibold text-[#0F8A5F] tabular-nums">
                                  {tt.quantity_available} left
                                </span>
                              )}
                            </div>

                            {canBuy && (
                              <div className="inline-flex items-center gap-1.5 rounded-xl border border-[#E6E2EE] bg-white p-1 shadow-[0_1px_2px_rgba(22,18,36,0.03)]">
                                <button
                                  type="button"
                                  aria-label={`Decrease ${tt.name} quantity`}
                                  onClick={() => setQty(tt.id, qty - 1, tt.quantity_available)}
                                  disabled={qty <= 0}
                                  className="flex h-7 w-7 items-center justify-center rounded-lg text-[#5B546D] hover:bg-[#F3F1F7] disabled:opacity-30"
                                >
                                  <Minus className="h-3.5 w-3.5" />
                                </button>
                                <span className="w-6 text-center text-sm font-bold text-[#161224] tabular-nums">
                                  {qty}
                                </span>
                                <button
                                  type="button"
                                  aria-label={`Increase ${tt.name} quantity`}
                                  onClick={() => setQty(tt.id, qty + 1, tt.quantity_available)}
                                  disabled={qty >= Math.min(tt.quantity_available, MAX_QTY_PER_ITEM)}
                                  className="flex h-7 w-7 items-center justify-center rounded-lg text-[#5B546D] hover:bg-[#F3F1F7] disabled:opacity-30"
                                >
                                  <Plus className="h-3.5 w-3.5" />
                                </button>
                              </div>
                            )}
                          </div>

                          {(tt.sale_starts_at || tt.sale_ends_at) && (
                            <div className="mt-2.5 flex items-center gap-1.5 text-[11px] text-[#847C99]">
                              <Clock className="h-3 w-3 shrink-0" />
                              <span className="truncate">
                                {tt.sale_starts_at
                                  ? `Opens ${formatDateTime(tt.sale_starts_at, event.timezone)}`
                                  : ''}
                                {tt.sale_starts_at && tt.sale_ends_at ? ' · ' : ''}
                                {tt.sale_ends_at
                                  ? `Closes ${formatDateTime(tt.sale_ends_at, event.timezone)}`
                                  : ''}
                              </span>
                            </div>
                          )}
                        </div>
                      );
                    })
                  )}

                  {selection.count > 0 && (
                    <div className="rounded-2xl border border-[#D7CAFF] bg-[#F6F3FF] p-4 space-y-2">
                      <div className="flex items-center justify-between text-xs text-[#5B546D]">
                        <span>Selected tickets</span>
                        <span className="font-semibold text-[#161224] tabular-nums">
                          {selection.count}
                        </span>
                      </div>
                      <div className="flex items-center justify-between font-display text-base font-bold text-[#161224]">
                        <span>Total</span>
                        <span className="tabular-nums">
                          {formatINR(selection.totalPaise, { showFree: true })}
                        </span>
                      </div>
                    </div>
                  )}

                  {!isAuthenticated ? (
                    <Button
                      fullWidth
                      size="lg"
                      onClick={() =>
                        navigate('/login', { state: { from: { pathname: `/events/${event.id}` } } })
                      }
                    >
                      Sign in to book tickets
                    </Button>
                  ) : !isCustomer ? (
                    <div className="flex items-start gap-2 rounded-xl border border-[#FDE6A8] bg-[#FFFBEB] p-3 text-xs text-[#925406]">
                      <Info className="mt-0.5 h-4 w-4 shrink-0" />
                      <span>
                        Ticket bookings require a <strong>Customer</strong> account. Signed in as{' '}
                        <strong className="capitalize">{user?.role}</strong>.
                      </span>
                    </div>
                  ) : (
                    <Button
                      fullWidth
                      size="lg"
                      disabled={selection.count === 0 || !isPublished || hasEnded}
                      loading={bookingMutation.isPending}
                      onClick={() => bookingMutation.mutate()}
                    >
                      {selection.count === 0
                        ? 'Select tickets to continue'
                        : `Reserve ${selection.count} ${selection.count === 1 ? 'ticket' : 'tickets'}`}
                    </Button>
                  )}

                  <div className="flex items-center justify-center gap-1.5 pt-1 text-[11px] text-[#847C99]">
                    <ShieldCheck className="h-3.5 w-3.5 text-[#0F8A5F]" />
                    <span>Server-verified pricing · Razorpay Checkout</span>
                  </div>
                </CardContent>
              </Card>
            </div>
          </div>
        </div>
      </div>

      {/* Native-app-like Sticky Mobile/Tablet Checkout Bar (hidden on lg+) */}
      {isPublished && !hasEnded && (isCustomer || !isAuthenticated) && (
        <div className="glass-chrome fixed inset-x-0 bottom-[64px] z-30 border-t border-[#E6E2EE] px-4 py-2.5 shadow-[0_-4px_20px_rgba(22,18,36,0.06)] md:bottom-0 md:pb-safe lg:hidden">
          <div className="mx-auto flex max-w-2xl items-center justify-between gap-3">
            <div className="min-w-0">
              {selection.count > 0 ? (
                <>
                  <p className="text-[11px] font-medium text-[#5B546D] tabular-nums">
                    {selection.count} {selection.count === 1 ? 'ticket' : 'tickets'} selected
                  </p>
                  <p className="font-display text-base font-extrabold text-[#161224] tabular-nums">
                    {formatINR(selection.totalPaise, { showFree: true })}
                  </p>
                </>
              ) : (
                <>
                  <p className="text-[11px] font-medium text-[#847C99]">From</p>
                  <p className="font-display text-base font-extrabold text-[#161224] tabular-nums">
                    {selection.lowestPaise !== null
                      ? formatINR(selection.lowestPaise, { showFree: true })
                      : 'Unavailable'}
                  </p>
                </>
              )}
            </div>
            <Button
              size="md"
              loading={bookingMutation.isPending}
              disabled={selection.lowestPaise === null && selection.count === 0}
              onClick={handlePrimaryCta}
            >
              {!isAuthenticated
                ? 'Sign in to book'
                : selection.count === 0
                  ? 'Select tickets'
                  : 'Reserve now'}
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
