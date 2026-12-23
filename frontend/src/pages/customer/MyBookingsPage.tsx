import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { ArrowUpRight, Calendar, Clock, Ticket } from 'lucide-react';
import { listMyBookings } from '@/api/bookings';
import { getEvent } from '@/api/events';
import { StatusBadge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { EmptyState, ErrorBanner, PageHeader, Pagination, Skeleton } from '@/components/ui/Feedback';
import { cn, formatDateTime, formatEventDate, formatINR } from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';
import type { BookingRead } from '@/types/api';

function BookingListRow({ booking }: { booking: BookingRead }) {
  // BookingRead only carries event_id; fetch cached event metadata to show title & date cleanly.
  const eventQuery = useQuery({
    queryKey: ['event', booking.event_id],
    queryFn: () => getEvent(booking.event_id),
    staleTime: 5 * 60_000,
    retry: false,
  });

  const ticketCount = booking.items.reduce((sum, item) => sum + item.quantity, 0);
  const event = eventQuery.data;
  const isPending = booking.status === 'pending';

  return (
    <Link
      to={`/my/bookings/${booking.id}`}
      className={cn(
        'bento-card-interactive group block p-4 sm:p-5',
        isPending && 'border-[#FDE6A8] bg-gradient-to-r from-white to-[#FFFDF5]',
      )}
    >
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0 flex-1 space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-lg bg-[#F1ECFF] px-2 py-0.5 font-mono text-[11px] font-semibold text-[#5B38F5]">
              {booking.reference}
            </span>
            <StatusBadge status={booking.status} />
          </div>

          <h3 className="truncate font-display text-base font-bold text-[#161224] transition-colors group-hover:text-[#6D4AFF] sm:text-[17px]">
            {event ? event.title : `Event #${booking.event_id}`}
          </h3>

          <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs text-[#5B546D]">
            {event && (
              <span className="inline-flex items-center gap-1.5">
                <Calendar className="h-3.5 w-3.5 shrink-0 text-[#6D4AFF]" />
                <span>
                  {formatEventDate(event.start_datetime, event.timezone)} · {event.city}
                </span>
              </span>
            )}
            <span className="inline-flex items-center gap-1.5">
              <Ticket className="h-3.5 w-3.5 shrink-0 text-[#847C99]" />
              <span>
                {ticketCount} {ticketCount === 1 ? 'ticket' : 'tickets'}
              </span>
            </span>
            <span className="inline-flex items-center gap-1.5 text-[#847C99]">
              <Clock className="h-3.5 w-3.5 shrink-0" />
              <span>{formatDateTime(booking.created_at)}</span>
            </span>
          </div>
        </div>

        <div className="flex items-center justify-between border-t border-[#F1EEF6] pt-3 sm:flex-col sm:items-end sm:border-0 sm:pt-0 shrink-0">
          <p className="font-display text-lg font-extrabold text-[#161224] tabular-nums">
            {formatINR(booking.total_paise, { showFree: true })}
          </p>
          <span className="mt-0.5 inline-flex items-center gap-1 text-xs font-semibold text-[#6D4AFF]">
            {isPending ? 'Complete payment' : 'View details'}
            <ArrowUpRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5" />
          </span>
        </div>
      </div>
    </Link>
  );
}

export function MyBookingsPage() {
  const [page, setPage] = useState(1);

  const query = useQuery({
    queryKey: ['my-bookings', page],
    queryFn: () => listMyBookings(page, 10),
    placeholderData: (prev) => prev,
  });

  return (
    <div className="ambient-lavender min-h-[70vh]">
      <div className="mx-auto max-w-5xl px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
        <PageHeader
          title="My Bookings"
          description={
            query.data
              ? `${query.data.total} total ${query.data.total === 1 ? 'booking' : 'bookings'} — manage holds, payments, and PDF passes.`
              : 'Track seat holds, confirm payments, and download your QR passes.'
          }
          actions={
            <Link to="/events">
              <Button variant="outline" size="sm">
                Explore events
              </Button>
            </Link>
          }
        />

        {query.isError && (
          <ErrorBanner
            message={getErrorMessage(query.error)}
            onRetry={() => query.refetch()}
            className="mb-5"
          />
        )}

        {query.isLoading ? (
          <div className="space-y-3.5">
            {Array.from({ length: 3 }).map((_, i) => (
              <Skeleton key={i} className="h-28 w-full rounded-2xl" />
            ))}
          </div>
        ) : query.data && query.data.items.length === 0 ? (
          <EmptyState
            icon={<Ticket className="h-6 w-6" />}
            title="No bookings yet"
            description="Explore upcoming events and reserve your first seats."
            action={
              <Link to="/events">
                <Button>Explore events</Button>
              </Link>
            }
          />
        ) : (
          <div className="space-y-3.5">
            {query.data?.items.map((booking) => (
              <BookingListRow key={booking.id} booking={booking} />
            ))}
            {query.data && (
              <Pagination
                page={query.data.page}
                pageSize={query.data.page_size}
                total={query.data.total}
                onPageChange={setPage}
              />
            )}
          </div>
        )}
      </div>
    </div>
  );
}
