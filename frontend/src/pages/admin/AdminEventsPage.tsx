import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { CalendarDays, Check, CheckCircle2, MapPin, X } from 'lucide-react';
import { approveEvent, listAdminEvents, listPendingEvents, rejectEvent } from '@/api/admin';
import { cancelEvent } from '@/api/events';
import { StatusBadge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Textarea } from '@/components/ui/FormControls';
import { EmptyState, ErrorBanner, PageHeader, Pagination, Skeleton } from '@/components/ui/Feedback';
import { Modal } from '@/components/ui/Modal';
import { cn, formatDateTime, formatEventDate } from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';
import type { AdminEventRead, EventStatus } from '@/types/api';

const STATUS_OPTIONS: Array<{ label: string; value: EventStatus | 'all' }> = [
  { label: 'All', value: 'all' },
  { label: 'Pending Approval', value: 'pending_approval' },
  { label: 'Published', value: 'published' },
  { label: 'Draft', value: 'draft' },
  { label: 'Rejected', value: 'rejected' },
  { label: 'Cancelled', value: 'cancelled' },
  { label: 'Completed', value: 'completed' },
];

export function AdminEventsPage({ mode }: { mode: 'pending' | 'all' }) {
  const queryClient = useQueryClient();
  const [page, setPage] = useState(1);
  const [statusFilter, setStatusFilter] = useState<EventStatus | 'all'>('all');
  const [rejectTarget, setRejectTarget] = useState<AdminEventRead | null>(null);
  const [rejectReason, setRejectReason] = useState('');
  const [cancelTarget, setCancelTarget] = useState<AdminEventRead | null>(null);

  const query = useQuery({
    queryKey: ['admin-events', mode, statusFilter, page],
    queryFn: () =>
      mode === 'pending'
        ? listPendingEvents(page, 20)
        : listAdminEvents({
            page,
            page_size: 20,
            status: statusFilter === 'all' ? undefined : statusFilter,
          }),
    placeholderData: (prev) => prev,
  });

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ['admin-events'] });
    queryClient.invalidateQueries({ queryKey: ['admin-overview'] });
    queryClient.invalidateQueries({ queryKey: ['public-events'] });
  };

  const approveMutation = useMutation({
    mutationFn: (eventId: number) => approveEvent(eventId),
    onSuccess: (ev) => {
      toast.success(`Approved "${ev.title}". It is now live!`);
      invalidate();
    },
    onError: (err) => toast.error(getErrorMessage(err)),
  });

  const rejectMutation = useMutation({
    mutationFn: () => rejectEvent(rejectTarget!.id, rejectReason.trim()),
    onSuccess: (ev) => {
      setRejectTarget(null);
      setRejectReason('');
      toast.success(`Rejected "${ev.title}". Organizer can revise and resubmit.`);
      invalidate();
    },
    onError: (err) => toast.error(getErrorMessage(err)),
  });

  const cancelMutation = useMutation({
    mutationFn: () => cancelEvent(cancelTarget!.id),
    onSuccess: (ev) => {
      setCancelTarget(null);
      toast.success(`Cancelled "${ev.title}". Refunds queued for paid bookings.`);
      invalidate();
    },
    onError: (err) => toast.error(getErrorMessage(err)),
  });

  return (
    <div>
      <PageHeader
        title={mode === 'pending' ? 'Approval Queue' : 'All Platform Events'}
        description={
          mode === 'pending'
            ? 'Oldest submissions first. Approve to publish or reject with actionable feedback.'
            : 'Monitor and moderate every event across Eventora.'
        }
      />

      {mode === 'all' && (
        <div className="no-scrollbar mb-6 flex items-center gap-2 overflow-x-auto pb-1">
          {STATUS_OPTIONS.map((opt) => (
            <button
              key={opt.value}
              type="button"
              onClick={() => {
                setStatusFilter(opt.value);
                setPage(1);
              }}
              className={cn(
                'shrink-0 rounded-full px-3.5 py-1.5 text-xs font-semibold transition-all duration-150',
                statusFilter === opt.value
                  ? 'bg-[#6D4AFF] text-white shadow-xs'
                  : 'border border-[#E6E2EE] bg-white text-[#5B546D] hover:border-[#D7CAFF] hover:text-[#161224]',
              )}
            >
              {opt.label}
            </button>
          ))}
        </div>
      )}

      {query.isError && (
        <ErrorBanner message={getErrorMessage(query.error)} onRetry={() => query.refetch()} className="mb-5" />
      )}

      {query.isLoading ? (
        <div className="space-y-3.5">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-28 rounded-2xl" />
          ))}
        </div>
      ) : query.data && query.data.items.length === 0 ? (
        <EmptyState
          icon={<CheckCircle2 className="h-6 w-6" />}
          title={mode === 'pending' ? 'Approval queue is clear' : 'No events match this filter'}
          description={
            mode === 'pending'
              ? 'All submitted events have been reviewed.'
              : 'Try selecting another status filter.'
          }
        />
      ) : (
        <div className="space-y-4">
          {query.data?.items.map((ev) => (
            <div key={ev.id} className="bento-card p-5">
              <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
                <div className="min-w-0 flex-1 space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusBadge status={ev.status} />
                    <span className="rounded-full bg-[#F1ECFF] px-2.5 py-0.5 text-[11px] font-semibold text-[#5B38F5]">
                      {ev.category.name}
                    </span>
                    <span className="font-mono text-[11px] text-[#847C99]">
                      Event #{ev.id} · Org #{ev.organizer_id}
                    </span>
                  </div>
                  <h3 className="font-display text-lg font-bold text-[#161224]">{ev.title}</h3>
                  <p className="line-clamp-2 text-sm text-[#5B546D]">{ev.description}</p>
                  <div className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-[#847C99]">
                    <span className="inline-flex items-center gap-1.5">
                      <CalendarDays className="h-3.5 w-3.5 text-[#6D4AFF]" />
                      {formatEventDate(ev.start_datetime, ev.timezone)} ({ev.timezone})
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <MapPin className="h-3.5 w-3.5" />
                      {ev.venue_name}, {ev.city}
                    </span>
                    {ev.submitted_at && <span>Submitted {formatDateTime(ev.submitted_at)}</span>}
                    {ev.reviewed_at && (
                      <span>
                        Reviewed {formatDateTime(ev.reviewed_at)} (Admin #{ev.reviewed_by_id})
                      </span>
                    )}
                  </div>
                  {ev.rejection_reason && (
                    <p className="rounded-xl border border-[#F9C6D0] bg-[#FFF1F3] px-3 py-2 text-xs text-[#991F38]">
                      <strong>Rejection reason:</strong> {ev.rejection_reason}
                    </p>
                  )}
                </div>

                <div className="flex shrink-0 flex-wrap items-center gap-2 border-t border-[#F1EEF6] pt-3 lg:border-0 lg:pt-0">
                  {ev.status === 'pending_approval' && (
                    <>
                      <Button
                        variant="success"
                        size="sm"
                        loading={approveMutation.isPending && approveMutation.variables === ev.id}
                        onClick={() => approveMutation.mutate(ev.id)}
                      >
                        <Check className="h-4 w-4" />
                        Approve
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        className="text-[#C93654] border-[#F9C6D0] hover:bg-[#FFF1F3]"
                        onClick={() => {
                          setRejectTarget(ev);
                          setRejectReason('');
                        }}
                      >
                        <X className="h-4 w-4" />
                        Reject
                      </Button>
                    </>
                  )}
                  {['draft', 'pending_approval', 'rejected', 'published'].includes(ev.status) && (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="text-[#C93654] hover:bg-[#FFF1F3]"
                      onClick={() => setCancelTarget(ev)}
                    >
                      Cancel
                    </Button>
                  )}
                </div>
              </div>
            </div>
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

      <Modal
        open={Boolean(rejectTarget)}
        onClose={() => setRejectTarget(null)}
        title={`Reject "${rejectTarget?.title ?? ''}"`}
        description="Provide clear feedback (min 5 characters) so the organizer can update and resubmit."
        footer={
          <>
            <Button variant="outline" onClick={() => setRejectTarget(null)}>Cancel</Button>
            <Button
              variant="danger"
              disabled={rejectReason.trim().length < 5}
              loading={rejectMutation.isPending}
              onClick={() => rejectMutation.mutate()}
            >
              Reject Event
            </Button>
          </>
        }
      >
        <Textarea
          label="Rejection reason"
          required
          rows={4}
          placeholder="Please clarify venue details and adjust the start date..."
          value={rejectReason}
          onChange={(e) => setRejectReason(e.target.value)}
        />
      </Modal>

      <Modal
        open={Boolean(cancelTarget)}
        onClose={() => setCancelTarget(null)}
        title={`Cancel "${cancelTarget?.title ?? ''}"?`}
        description="Cancelling queues full refunds for all confirmed paid bookings."
        footer={
          <>
            <Button variant="outline" onClick={() => setCancelTarget(null)}>Keep Event</Button>
            <Button variant="danger" loading={cancelMutation.isPending} onClick={() => cancelMutation.mutate()}>
              Confirm Cancel
            </Button>
          </>
        }
      >
        <p className="text-sm text-[#5B546D]">This action cannot be undone.</p>
      </Modal>
    </div>
  );
}
