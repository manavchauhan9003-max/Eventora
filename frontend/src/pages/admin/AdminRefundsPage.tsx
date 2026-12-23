import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { listAdminRefunds } from '@/api/admin';
import { StatusBadge } from '@/components/ui/Badge';
import { Card, CardContent } from '@/components/ui/Card';
import { ErrorBanner, PageHeader, Pagination, Skeleton } from '@/components/ui/Feedback';
import { ResponsiveDataView } from '@/components/ui/ResponsiveDataView';
import { cn, formatDateTime, formatINR, humanizeLabel } from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';
import type { RefundStatus } from '@/types/api';

const TABS: Array<{ label: string; value: RefundStatus | 'all' }> = [
  { label: 'All', value: 'all' },
  { label: 'Pending', value: 'pending' },
  { label: 'Processed', value: 'processed' },
  { label: 'Failed', value: 'failed' },
];

export function AdminRefundsPage() {
  const [status, setStatus] = useState<RefundStatus | 'all'>('all');
  const [page, setPage] = useState(1);

  const query = useQuery({
    queryKey: ['admin-refunds', status, page],
    queryFn: () =>
      listAdminRefunds({
        page,
        page_size: 20,
        status: status === 'all' ? undefined : status,
      }),
    placeholderData: (prev) => prev,
  });

  return (
    <div>
      <PageHeader
        title="Refund Monitor"
        description="Read-only log of Razorpay refunds queued by cancellations or late payments."
      />

      <div className="no-scrollbar mb-5 flex items-center gap-2 overflow-x-auto pb-1">
        {TABS.map((t) => (
          <button
            key={t.value}
            type="button"
            onClick={() => {
              setStatus(t.value);
              setPage(1);
            }}
            className={cn(
              'shrink-0 rounded-full px-4 py-1.5 text-xs font-semibold transition-all duration-150',
              status === t.value
                ? 'bg-[#6D4AFF] text-white shadow-xs'
                : 'border border-[#E6E2EE] bg-white text-[#5B546D] hover:border-[#D7CAFF] hover:text-[#161224]',
            )}
          >
            {t.label}
          </button>
        ))}
      </div>

      {query.isError && (
        <ErrorBanner message={getErrorMessage(query.error)} onRetry={() => query.refetch()} className="mb-5" />
      )}

      <Card>
        <CardContent>
          {query.isLoading ? (
            <div className="space-y-3">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-14" />
              ))}
            </div>
          ) : (
            <ResponsiveDataView
              data={query.data?.items ?? []}
              keyExtractor={(r) => r.id}
              empty={<p className="py-10 text-center text-sm text-[#847C99]">No refunds found for this status.</p>}
              columns={[
                { key: 'id', header: 'Refund', render: (r) => <span className="font-mono text-xs text-[#5B546D]">#{r.id}</span> },
                { key: 'pay', header: 'Payment', render: (r) => <span className="font-mono text-xs text-[#5B546D]">#{r.payment_id}</span> },
                { key: 'reason', header: 'Reason', render: (r) => <span className="text-xs text-[#5B546D]">{humanizeLabel(r.reason)}</span> },
                { key: 'amt', header: 'Amount', align: 'right', render: (r) => <span className="font-bold tabular-nums">{formatINR(r.amount_paise)}</span> },
                { key: 'status', header: 'Status', render: (r) => <StatusBadge status={r.status} /> },
                { key: 'att', header: 'Attempts', align: 'center', render: (r) => <span className="tabular-nums text-xs">{r.attempts}</span> },
                { key: 'created', header: 'Created', render: (r) => <span className="text-xs text-[#847C99]">{formatDateTime(r.created_at)}</span> },
                {
                  key: 'note',
                  header: 'Details',
                  render: (r) =>
                    r.failure_reason ? (
                      <span className="max-w-xs truncate block text-xs text-[#C93654]" title={r.failure_reason}>
                        {r.failure_reason}
                      </span>
                    ) : r.provider_refund_id ? (
                      <span className="font-mono text-xs text-[#5B546D]">{r.provider_refund_id}</span>
                    ) : (
                      <span className="text-xs text-[#847C99]">—</span>
                    ),
                },
              ]}
              renderMobileCard={(r) => (
                <div className="space-y-2">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <p className="font-mono text-xs font-semibold text-[#5B546D]">
                        Refund #{r.id} · Pay #{r.payment_id}
                      </p>
                      <p className="mt-0.5 font-display text-base font-extrabold tabular-nums text-[#161224]">
                        {formatINR(r.amount_paise)}
                      </p>
                    </div>
                    <StatusBadge status={r.status} />
                  </div>
                  <p className="text-xs text-[#5B546D]">
                    {humanizeLabel(r.reason)} · {r.attempts} {r.attempts === 1 ? 'attempt' : 'attempts'}
                  </p>
                  {r.failure_reason && (
                    <p className="rounded-lg bg-[#FFF1F3] px-2.5 py-1.5 text-xs text-[#991F38]">
                      {r.failure_reason}
                    </p>
                  )}
                  <p className="text-[11px] text-[#847C99]">{formatDateTime(r.created_at)}</p>
                </div>
              )}
            />
          )}
          {query.data && (
            <Pagination
              page={query.data.page}
              pageSize={query.data.page_size}
              total={query.data.total}
              onPageChange={setPage}
            />
          )}
        </CardContent>
      </Card>
    </div>
  );
}
