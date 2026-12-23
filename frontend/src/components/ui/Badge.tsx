import type { ReactNode } from 'react';
import { cn, humanizeLabel } from '@/lib/format';

export type BadgeTone = 'slate' | 'indigo' | 'emerald' | 'amber' | 'rose' | 'sky';

const toneClasses: Record<BadgeTone, string> = {
  slate: 'bg-[#F3F1F7] text-[#5B546D] ring-[#E6E2EE]',
  indigo: 'bg-[#F1ECFF] text-[#5B38F5] ring-[#D7CAFF]',
  emerald: 'bg-[#ECFDF5] text-[#0F8A5F] ring-[#C6F0DF]',
  amber: 'bg-[#FFFBEB] text-[#B46A08] ring-[#FDE6A8]',
  rose: 'bg-[#FFF1F3] text-[#C93654] ring-[#F9C6D0]',
  sky: 'bg-[#EFF6FF] text-[#2563EB] ring-[#CFE2FF]',
};

export function Badge({
  tone = 'slate',
  className,
  children,
}: {
  tone?: BadgeTone;
  className?: string;
  children: ReactNode;
}) {
  return (
    <span
      className={cn(
        'inline-flex items-center rounded-full px-2.5 py-0.5 text-[11px] font-semibold tracking-[0.01em] ring-1 ring-inset whitespace-nowrap',
        toneClasses[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

const statusToneMap: Record<string, BadgeTone> = {
  // Event statuses
  draft: 'slate',
  pending_approval: 'amber',
  published: 'emerald',
  rejected: 'rose',
  cancelled: 'rose',
  completed: 'sky',
  // Booking / Payment / Refund statuses
  pending: 'amber',
  confirmed: 'emerald',
  expired: 'slate',
  initiated: 'slate',
  created: 'amber',
  captured: 'emerald',
  refunded: 'sky',
  processed: 'emerald',
  failed: 'rose',
  // Ticket / Scan statuses
  valid: 'emerald',
  checked_in: 'indigo',
  already_checked_in: 'amber',
  event_mismatch: 'amber',
  unauthorized: 'rose',
  invalid: 'rose',
  // System statuses
  up: 'emerald',
  ok: 'emerald',
  down: 'rose',
  stale: 'amber',
  disabled: 'slate',
  unknown: 'slate',
  // Roles
  customer: 'sky',
  organizer: 'indigo',
  admin: 'rose',
};

export function StatusBadge({ status, className }: { status: string; className?: string }) {
  return (
    <Badge tone={statusToneMap[status] ?? 'slate'} className={className}>
      {humanizeLabel(status)}
    </Badge>
  );
}
