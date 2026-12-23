import { useEffect, useState } from 'react';
import { Calendar, Loader2, MapPin, ShieldCheck } from 'lucide-react';
import { getTicketQrPng } from '@/api/tickets';
import { StatusBadge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { ErrorBanner } from '@/components/ui/Feedback';
import { Modal } from '@/components/ui/Modal';
import { formatEventDate, formatEventTime } from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';
import type { TicketRead } from '@/types/api';

export function QrPassModal({
  open,
  onClose,
  ticket,
}: {
  open: boolean;
  onClose: () => void;
  ticket: TicketRead;
}) {
  const [objectUrl, setObjectUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    let active = true;
    let url: string | null = null;

    setLoading(true);
    setError(null);
    setObjectUrl(null);

    getTicketQrPng(ticket.id)
      .then((pngBlob) => {
        if (!active) return;
        url = URL.createObjectURL(pngBlob);
        setObjectUrl(url);
      })
      .catch((err) => {
        if (!active) return;
        setError(getErrorMessage(err, 'Could not load QR pass image.'));
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [open, ticket.id]);

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Entry QR Pass"
      description="Show this QR code at the venue gate for instant verification."
      size="sm"
      footer={
        <>
          <div className="mr-auto hidden items-center gap-1.5 text-[11px] text-[#847C99] sm:flex">
            <ShieldCheck className="h-3.5 w-3.5 text-[#0F8A5F]" />
            <span>Signed QR</span>
          </div>
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
        </>
      }
    >
      <div className="flex flex-col items-center gap-4 text-center">
        {/* Crisp white quiet-zone frame for reliable gate scanning */}
        <div className="flex aspect-square w-full max-w-[240px] items-center justify-center rounded-2xl border border-[#E6E2EE] bg-white p-3.5 shadow-[0_6px_20px_rgba(22,18,36,0.06)]">
          {loading ? (
            <div className="flex flex-col items-center gap-2 text-[#5B546D]">
              <Loader2 className="h-7 w-7 animate-spin text-[#6D4AFF]" />
              <span className="text-xs font-medium">Loading QR...</span>
            </div>
          ) : error ? (
            <div className="w-full px-1">
              <ErrorBanner message={error} />
            </div>
          ) : objectUrl ? (
            <img
              src={objectUrl}
              alt={`QR code for ticket ${ticket.ticket_code}`}
              className="h-full w-full object-contain"
            />
          ) : null}
        </div>

        {/* Focused 3 key ticket details */}
        <div className="w-full rounded-2xl border border-[#F1EEF6] bg-[#FAF9FC] p-4 text-left space-y-2.5">
          <div className="flex items-start justify-between gap-2.5">
            <p className="font-display text-base font-bold leading-snug text-[#161224] min-w-0">
              {ticket.event.title}
            </p>
            <StatusBadge status={ticket.status} className="shrink-0" />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-y border-dashed border-[#E6E2EE] py-2">
            <span className="text-[11px] font-bold uppercase tracking-wider text-[#6D4AFF]">
              {ticket.ticket_type_name}
            </span>
            <span className="font-mono text-xs font-semibold text-[#161224]">
              {ticket.ticket_code}
            </span>
          </div>

          <div className="space-y-1.5 text-xs text-[#5B546D]">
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
        </div>
      </div>
    </Modal>
  );
}
