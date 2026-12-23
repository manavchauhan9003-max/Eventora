import { useQuery } from '@tanstack/react-query';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { CheckCircle2, Clock, Ticket, XCircle } from 'lucide-react';
import { getAdminTicketStats } from '@/api/admin';
import { Card, CardContent, CardHeader, StatCard } from '@/components/ui/Card';
import { ErrorBanner, PageHeader, Skeleton } from '@/components/ui/Feedback';
import { formatNumber, humanizeLabel } from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';

export function AdminTicketsPage() {
  const query = useQuery({
    queryKey: ['admin-ticket-stats'],
    queryFn: getAdminTicketStats,
  });

  const data = query.data;
  const chartData = Object.entries(data?.scans_by_result ?? {}).map(([key, count]) => ({
    outcome: humanizeLabel(key),
    count,
  }));

  return (
    <div>
      <PageHeader
        title="Ticket Statistics"
        description="Aggregate ticket states and check-in audit outcomes across all events."
      />

      {query.isError && (
        <ErrorBanner message={getErrorMessage(query.error)} onRetry={() => query.refetch()} className="mb-5" />
      )}

      {query.isLoading || !data ? (
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
          {Array.from({ length: 5 }).map((_, i) => (
            <Skeleton key={i} className="h-28 rounded-2xl" />
          ))}
        </div>
      ) : (
        <>
          <div className="mb-5 grid grid-cols-2 gap-4 lg:grid-cols-5">
            <StatCard featured label="Total Issued" value={formatNumber(data.total_tickets)} icon={<Ticket className="h-5 w-5" />} tone="slate" />
            <StatCard label="Valid" value={formatNumber(data.valid)} icon={<Clock className="h-5 w-5" />} tone="emerald" />
            <StatCard label="Checked In" value={formatNumber(data.checked_in)} icon={<CheckCircle2 className="h-5 w-5" />} tone="indigo" />
            <StatCard label="Cancelled" value={formatNumber(data.cancelled)} icon={<XCircle className="h-5 w-5" />} tone="rose" />
            <StatCard label="Expired" value={formatNumber(data.expired)} icon={<Clock className="h-5 w-5" />} tone="amber" />
          </div>

          <Card>
            <CardHeader
              title="Scan Outcomes Breakdown"
              description="Totals from the append-only ticket_scan_logs audit table."
            />
            <CardContent className="h-80">
              {chartData.length === 0 ? (
                <div className="flex h-full items-center justify-center text-sm text-[#847C99]">
                  No scans recorded yet.
                </div>
              ) : (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={chartData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#EFEBF5" vertical={false} />
                    <XAxis dataKey="outcome" tick={{ fontSize: 11, fill: '#847C99' }} axisLine={false} tickLine={false} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#847C99' }} axisLine={false} tickLine={false} />
                    <Tooltip contentStyle={{ borderRadius: 12, borderColor: '#E6E2EE', fontSize: 12 }} />
                    <Bar dataKey="count" fill="#6D4AFF" radius={[8, 8, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              )}
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}
