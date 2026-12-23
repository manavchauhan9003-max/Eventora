import { useQuery } from '@tanstack/react-query';
import { Activity, Database, Mail, RefreshCw, Server } from 'lucide-react';
import { getSystemStatus } from '@/api/admin';
import { BentoGrid, BentoTile } from '@/components/ui/BentoGrid';
import { StatusBadge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { CardContent, CardHeader } from '@/components/ui/Card';
import { ErrorBanner, PageHeader, Skeleton } from '@/components/ui/Feedback';
import { formatDurationSeconds } from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';

export function AdminSystemStatusPage() {
  const query = useQuery({
    queryKey: ['admin-system-status'],
    queryFn: getSystemStatus,
    // Poll every 30s once settled; avoid piling requests when backend Redis checks are slow.
    refetchInterval: (q) => (q.state.status === 'error' ? false : 30_000),
  });

  const data = query.data;

  return (
    <div className="max-w-5xl">
      <PageHeader
        title="System Health"
        description="Live operational telemetry from PostgreSQL, Redis, Celery workers, and email outbox. Refreshes every 30s."
        actions={
          <Button variant="outline" size="sm" onClick={() => query.refetch()} loading={query.isFetching}>
            <RefreshCw className="h-4 w-4" />
            Refresh
          </Button>
        }
      />

      {query.isError && (
        <ErrorBanner message={getErrorMessage(query.error)} onRetry={() => query.refetch()} className="mb-5" />
      )}

      {query.isLoading || !data ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-36 rounded-2xl" />
          ))}
        </div>
      ) : (
        <BentoGrid>
          <BentoTile span={6}>
            <CardHeader
              title="PostgreSQL Database"
              action={
                <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#F1ECFF] text-[#6D4AFF]">
                  <Database className="h-4.5 w-4.5" />
                </span>
              }
            />
            <CardContent className="flex items-center justify-between">
              <span className="text-sm text-[#5B546D]">Connection status</span>
              <StatusBadge status={data.database} className="px-3 py-1 text-xs" />
            </CardContent>
          </BentoTile>

          <BentoTile span={6}>
            <CardHeader
              title="Redis Cache & Broker"
              action={
                <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#F1ECFF] text-[#6D4AFF]">
                  <Server className="h-4.5 w-4.5" />
                </span>
              }
            />
            <CardContent className="flex items-center justify-between">
              <span className="text-sm text-[#5B546D]">Availability</span>
              <StatusBadge status={data.redis} className="px-3 py-1 text-xs" />
            </CardContent>
          </BentoTile>

          <BentoTile span={6}>
            <CardHeader
              title="Background Jobs (Celery)"
              action={
                <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#F1ECFF] text-[#6D4AFF]">
                  <Activity className="h-4.5 w-4.5" />
                </span>
              }
            />
            <CardContent className="space-y-3 text-sm">
              <div className="flex items-center justify-between">
                <span className="text-[#5B546D]">Worker status</span>
                <StatusBadge status={data.background_jobs.status} />
              </div>
              <div className="flex items-center justify-between">
                <span className="text-[#5B546D]">Heartbeat age</span>
                <span className="font-mono text-xs font-semibold tabular-nums text-[#161224]">
                  {formatDurationSeconds(data.background_jobs.heartbeat_age_seconds)}
                </span>
              </div>
            </CardContent>
          </BentoTile>

          <BentoTile span={6}>
            <CardHeader
              title="Email Outbox"
              action={
                <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#F1ECFF] text-[#6D4AFF]">
                  <Mail className="h-4.5 w-4.5" />
                </span>
              }
            />
            <CardContent className="grid grid-cols-2 gap-2.5 text-xs">
              <div className="rounded-xl border border-[#F1EEF6] bg-[#FAF9FC] p-3">
                <p className="text-[#847C99]">Pending</p>
                <p className="mt-1 font-display text-xl font-bold tabular-nums text-[#161224]">
                  {data.email_outbox.pending}
                </p>
              </div>
              <div className="rounded-xl bg-[#FFFBEB] p-3">
                <p className="text-[#925406]">Overdue</p>
                <p className="mt-1 font-display text-xl font-bold tabular-nums text-[#B46A08]">
                  {data.email_outbox.overdue}
                </p>
              </div>
              <div className="rounded-xl bg-[#FFF1F3] p-3">
                <p className="text-[#991F38]">Failed</p>
                <p className="mt-1 font-display text-xl font-bold tabular-nums text-[#C93654]">
                  {data.email_outbox.failed}
                </p>
              </div>
              <div className="rounded-xl border border-[#F1EEF6] bg-[#FAF9FC] p-3">
                <p className="text-[#847C99]">Oldest pending</p>
                <p className="mt-1 font-mono text-sm font-bold tabular-nums text-[#161224]">
                  {formatDurationSeconds(data.email_outbox.oldest_pending_age_seconds)}
                </p>
              </div>
            </CardContent>
          </BentoTile>
        </BentoGrid>
      )}
    </div>
  );
}
