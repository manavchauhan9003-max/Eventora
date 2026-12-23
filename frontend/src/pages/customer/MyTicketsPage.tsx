import { useCallback, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Calendar, FileText, MapPin, QrCode, X } from 'lucide-react';
import { downloadTicketPdf, listMyTickets } from '@/api/tickets';
import { PdfPreviewModal } from '@/components/shared/PdfPreviewModal';
import { QrPassModal } from '@/components/shared/QrPassModal';
import { StatusBadge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { EmptyState, ErrorBanner, PageHeader, Pagination, Skeleton } from '@/components/ui/Feedback';
import { formatDateTime, formatEventDate, formatEventTime } from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';
import type { TicketRead } from '@/types/api';

export function MyTicketsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const bookingIdParam = searchParams.get('booking_id');
  const bookingId = bookingIdParam ? Number(bookingIdParam) : undefined;

  const [page, setPage] = useState(1);
  const [qrTicket, setQrTicket] = useState<TicketRead | null>(null);
  const [pdfTicket, setPdfTicket] = useState<TicketRead | null>(null);

  const query = useQuery({
    queryKey: ['my-tickets', { page, bookingId }],
    queryFn: () => listMyTickets({ page, page_size: 12, booking_id: bookingId }),
    placeholderData: (prev) => prev,
  });

  const loadPdfPreview = useCallback(() => downloadTicketPdf(pdfTicket!.id), [pdfTicket]);

  return (
    <div className="ambient-lavender min-h-[70vh]">
      <div className="mx-auto max-w-6xl px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
        <PageHeader
          title="My Passes"
          description="Tap View QR Pass for quick gate scanning, or PDF to preview and confirm download."
          actions={
            bookingId ? (
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  setSearchParams({});
                  setPage(1);
                }}
              >
                <X className="h-4 w-4" />
                Booking #{bookingId} — Show all
              </Button>
            ) : (
              <Link to="/my/bookings">
                <Button variant="outline" size="sm">
                  View Bookings
                </Button>
              </Link>
            )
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
          <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-56 rounded-2xl" />
            ))}
          </div>
        ) : query.data && query.data.items.length === 0 ? (
          <EmptyState
            icon={<QrCode className="h-6 w-6" />}
            title="No passes yet"
            description="Your digital QR tickets appear here automatically once a booking is confirmed."
            action={
              <Link to="/events">
                <Button>Explore events</Button>
              </Link>
            }
          />
        ) : (
          <>
            <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
              {query.data?.items.map((ticket) => {
                const downloadable = ticket.status !== 'cancelled';
                return (
                  <div
                    key={ticket.id}
                    className="bento-card flex flex-col overflow-hidden"
                  >
                    {/* Minimalist lavender pass header */}
                    <div className="flex items-center justify-between gap-3 bg-[#F6F3FF] px-5 py-3.5">
                      <div className="min-w-0">
                        <p className="truncate text-[10px] font-bold uppercase tracking-widest text-[#6D4AFF]">
                          {ticket.ticket_type_name}
                        </p>
                        <p className="mt-0.5 font-mono text-sm font-semibold text-[#161224]">
                          {ticket.ticket_code}
                        </p>
                      </div>
                      <StatusBadge status={ticket.status} />
                    </div>

                    {/* Perforated pass divider */}
                    <div className="relative flex items-center" aria-hidden="true">
                      <span className="h-4 w-2 rounded-r-full border-y border-r border-[#E6E2EE] bg-[#FAF9FC]" />
                      <div className="flex-1 border-t border-dashed border-[#D7CAFF]" />
                      <span className="h-4 w-2 rounded-l-full border-y border-l border-[#E6E2EE] bg-[#FAF9FC]" />
                    </div>

                    <div className="flex flex-1 flex-col p-5">
                      <Link
                        to={`/events/${ticket.event.id}`}
                        className="font-display text-base font-bold text-[#161224] transition-colors hover:text-[#6D4AFF]"
                      >
                        {ticket.event.title}
                      </Link>

                      <div className="mt-3 space-y-1.5 text-xs text-[#5B546D]">
                        <div className="flex items-center gap-2">
                          <Calendar className="h-3.5 w-3.5 shrink-0 text-[#6D4AFF]" />
                          <span>
                            {formatEventDate(ticket.event.start_datetime)} ·{' '}
                            {formatEventTime(ticket.event.start_datetime)}
                          </span>
                        </div>
                        <div className="flex items-center gap-2">
                          <MapPin className="h-3.5 w-3.5 shrink-0 text-[#847C99]" />
                          <span className="truncate">
                            {ticket.event.venue_name}, {ticket.event.city}
                          </span>
                        </div>
                      </div>

                      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-[#847C99]">
                        <span className="font-mono">Ref: {ticket.booking_reference}</span>
                        <span>Issued {formatDateTime(ticket.issued_at)}</span>
                        {ticket.checked_in_at && (
                          <span className="font-semibold text-[#5B38F5]">
                            Checked in {formatDateTime(ticket.checked_in_at)}
                          </span>
                        )}
                      </div>

                      <div className="mt-auto flex flex-wrap items-center gap-2 pt-5">
                        <Button
                          size="sm"
                          disabled={!downloadable}
                          onClick={() => setQrTicket(ticket)}
                        >
                          <QrCode className="h-3.5 w-3.5" />
                          View QR Pass
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={!downloadable}
                          onClick={() => setPdfTicket(ticket)}
                        >
                          <FileText className="h-3.5 w-3.5" />
                          PDF
                        </Button>
                        <Link to={`/my/bookings/${ticket.booking_id}`} className="ml-auto">
                          <Button size="sm" variant="ghost">
                            Booking
                          </Button>
                        </Link>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
            {query.data && (
              <Pagination
                page={query.data.page}
                pageSize={query.data.page_size}
                total={query.data.total}
                onPageChange={setPage}
              />
            )}
          </>
        )}

        {qrTicket && (
          <QrPassModal
            open={Boolean(qrTicket)}
            onClose={() => setQrTicket(null)}
            ticket={qrTicket}
          />
        )}

        {pdfTicket && (
          <PdfPreviewModal
            open={Boolean(pdfTicket)}
            onClose={() => setPdfTicket(null)}
            title={`Ticket PDF — ${pdfTicket.ticket_code}`}
            filename={`eventora-ticket-${pdfTicket.ticket_code}.pdf`}
            loadPdf={loadPdfPreview}
          />
        )}
      </div>
    </div>
  );
}
