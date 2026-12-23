import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { CalendarDays, IndianRupee, RotateCcw, Ticket, Users } from 'lucide-react';
import {
  getAdminBookingsAnalytics,
  getAdminEventsAnalytics,
  getAdminOverview,
  getAdminRevenueAnalytics,
} from '@/api/admin';
import {
  AnalyticsFilterBar,
  type AnalyticsFilterState,
} from '@/components/shared/AnalyticsFilterBar';
import { BentoGrid, BentoTile } from '@/components/ui/BentoGrid';
import { StatusBadge } from '@/components/ui/Badge';
import { CardContent, CardHeader, StatCard } from '@/components/ui/Card';
import { ErrorBanner, PageHeader, Skeleton } from '@/components/ui/Feedback';
import { ResponsiveDataView } from '@/components/ui/ResponsiveDataView';
import { formatINR, formatNumber, formatPercent, formatShortDate } from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';

export function AdminOverviewPage() {
  const [filters, setFilters] = useState<AnalyticsFilterState>({
    date_from: '',
    date_to: '',
    timezone: 'Asia/Kolkata',
    group_by: 'day',
  });

  const shared = {
    date_from: filters.date_from || undefined,
    date_to: filters.date_to || undefined,
    timezone: filters.timezone,
  };

  const overviewQuery = useQuery({
    queryKey: ['admin-overview', shared],
    queryFn: () => getAdminOverview(shared),
  });

  const revenueQuery = useQuery({
    queryKey: ['admin-revenue', shared, filters.group_by],
    queryFn: () => getAdminRevenueAnalytics({ ...shared, group_by: filters.group_by }),
  });

  const bookingsQuery = useQuery({
    queryKey: ['admin-bookings', shared, filters.group_by],
    queryFn: () => getAdminBookingsAnalytics({ ...shared, group_by: filters.group_by }),
  });

  const eventsQuery = useQuery({
    queryKey: ['admin-events-analytics'],
    queryFn: () => getAdminEventsAnalytics(1, 10),
  });

  const ov = overviewQuery.data;

  const revenueData = (revenueQuery.data?.trend ?? []).map((p) => ({
    label: formatShortDate(p.period),
    Gross: Math.round(p.gross_paise / 100),
    Net: Math.round(p.net_paise / 100),
  }));

  const bookingData = (bookingsQuery.data?.trend ?? []).map((p) => ({
    label: formatShortDate(p.period),
    Confirmed: p.confirmed,
    Cancelled: p.cancelled,
    Expired: p.expired,
  }));

  return (
    <div>
      <PageHeader
        title="Platform Overview"
        description="System-wide telemetry across users, events, payments, refunds, and check-ins."
      />

      <AnalyticsFilterBar value={filters} onChange={setFilters} />

      {overviewQuery.isError && (
        <ErrorBanner message={getErrorMessage(overviewQuery.error)} className="mb-5" />
      )}

      {/* Bento KPI row */}
      {overviewQuery.isLoading || !ov ? (
        <div className="mb-5 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-28 rounded-2xl" />
          ))}
        </div>
      ) : (
        <div className="mb-5 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <StatCard
            featured
            label="Net Revenue"
            value={formatINR(ov.revenue.net_paise)}
            sublabel={`Payments ${formatINR(ov.payments.amount_paise)} (${ov.payments.count})`}
            icon={<IndianRupee className="h-5 w-5" />}
            tone="indigo"
          />
          <StatCard
            label="Tickets Sold"
            value={formatNumber(ov.tickets_sold)}
            sublabel={`${ov.confirmed_bookings} confirmed · ${ov.cancelled_bookings} cancelled`}
            icon={<Ticket className="h-5 w-5" />}
            tone="emerald"
          />
          <StatCard
            label="Total Users"
            value={formatNumber(ov.users.total)}
            sublabel={`${ov.users.active} active · ${ov.users.inactive} inactive`}
            icon={<Users className="h-5 w-5" />}
            tone="slate"
          />
          <StatCard
            label="Total Refunded"
            value={formatINR(ov.refunds.amount_paise)}
            sublabel={`${ov.refunds.count} refunds · Check-in ${formatPercent(ov.check_ins.check_in_percent)}`}
            icon={<RotateCcw className="h-5 w-5" />}
            tone="amber"
          />
        </div>
      )}

      {/* Status breakdown strip */}
      {ov && (
        <div className="mb-5 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          {Object.entries(ov.events_by_status).map(([status, count]) => (
            <div key={status} className="bento-card p-3.5 text-center">
              <StatusBadge status={status} />
              <p className="mt-2 font-display text-2xl font-bold tabular-nums text-[#161224]">
                {count}
              </p>
            </div>
          ))}
        </div>
      )}

      {/* Asymmetric Bento Charts + Performance Table */}
      <BentoGrid>
        <BentoTile span={7} tabletFull>
          <CardHeader title="Platform Revenue (INR)" description="Gross captured vs. net revenue" />
          <CardContent className="h-72">
            {revenueData.length === 0 ? (
              <div className="flex h-full items-center justify-center text-sm text-[#847C99]">
                No revenue records in this period.
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={revenueData}>
                  <defs>
                    <linearGradient id="admGrossFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#6D4AFF" stopOpacity={0.2} />
                      <stop offset="95%" stopColor="#6D4AFF" stopOpacity={0} />
                    </linearGradient>
                    <linearGradient id="admNetFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#0F8A5F" stopOpacity={0.18} />
                      <stop offset="95%" stopColor="#0F8A5F" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="#EFEBF5" vertical={false} />
                  <XAxis dataKey="label" tick={{ fontSize: 11, fill: '#847C99' }} axisLine={false} tickLine={false} />
                  <YAxis tick={{ fontSize: 11, fill: '#847C99' }} axisLine={false} tickLine={false} />
                  <Tooltip
                    formatter={(val: number) => `₹${val.toLocaleString('en-IN')}`}
                    contentStyle={{ borderRadius: 12, borderColor: '#E6E2EE', fontSize: 12 }}
                  />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <Area type="monotone" dataKey="Gross" stroke="#6D4AFF" fill="url(#admGrossFill)" strokeWidth={2} />
                  <Area type="monotone" dataKey="Net" stroke="#0F8A5F" fill="url(#admNetFill)" strokeWidth={2} />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </BentoTile>

        <BentoTile span={5} tabletFull>
          <CardHeader
            title="Platform Bookings"
            description={
              bookingsQuery.data
                ? `Conversion ${formatPercent(bookingsQuery.data.conversion_percent)}`
                : 'Confirmed, cancelled & expired'
            }
          />
          <CardContent className="h-72">
            {bookingData.length === 0 ? (
              <div className="flex h-full items-center justify-center text-sm text-[#847C99]">
                No booking records in this period.
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={bookingData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#EFEBF5" vertical={false} />
                  <XAxis dataKey="label" tick={{ fontSize: 11, fill: '#847C99' }} axisLine={false} tickLine={false} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#847C99' }} axisLine={false} tickLine={false} />
                  <Tooltip contentStyle={{ borderRadius: 12, borderColor: '#E6E2EE', fontSize: 12 }} />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <Bar dataKey="Confirmed" stackId="a" fill="#0F8A5F" />
                  <Bar dataKey="Cancelled" stackId="a" fill="#C93654" />
                  <Bar dataKey="Expired" stackId="a" fill="#B0A7C4" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </BentoTile>

        <BentoTile span={12} tabletFull>
          <CardHeader
            title="Event Performance"
            description="Platform-wide ticket sales and net revenue per event."
            action={<CalendarDays className="h-4 w-4 text-[#6D4AFF]" />}
          />
          <CardContent>
            <ResponsiveDataView
              data={eventsQuery.data?.items ?? []}
              keyExtractor={(ev) => ev.event_id}
              empty={<p className="py-8 text-center text-sm text-[#847C99]">No events recorded yet.</p>}
              columns={[
                {
                  key: 'title',
                  header: 'Event',
                  render: (ev) => <span className="font-semibold text-[#161224]">{ev.title}</span>,
                },
                { key: 'status', header: 'Status', render: (ev) => <StatusBadge status={ev.status} /> },
                { key: 'sold', header: 'Sold', align: 'right', render: (ev) => <span className="tabular-nums">{ev.tickets_sold}</span> },
                { key: 'avail', header: 'Available', align: 'right', render: (ev) => <span className="tabular-nums">{ev.tickets_available}</span> },
                { key: 'in', header: 'Checked In', align: 'right', render: (ev) => <span className="tabular-nums">{ev.checked_in}</span> },
                {
                  key: 'rev',
                  header: 'Net Revenue',
                  align: 'right',
                  render: (ev) => <span className="font-bold tabular-nums">{formatINR(ev.net_revenue_paise)}</span>,
                },
              ]}
              renderMobileCard={(ev) => (
                <div className="space-y-2.5">
                  <div className="flex items-start justify-between gap-2">
                    <p className="font-display text-sm font-bold text-[#161224]">{ev.title}</p>
                    <StatusBadge status={ev.status} />
                  </div>
                  <div className="grid grid-cols-4 gap-2 text-center text-xs">
                    <div className="rounded-lg bg-[#FAF9FC] p-2">
                      <p className="font-bold tabular-nums">{ev.tickets_sold}</p>
                      <p className="text-[10px] text-[#847C99]">Sold</p>
                    </div>
                    <div className="rounded-lg bg-[#FAF9FC] p-2">
                      <p className="font-bold tabular-nums">{ev.tickets_available}</p>
                      <p className="text-[10px] text-[#847C99]">Left</p>
                    </div>
                    <div className="rounded-lg bg-[#F1ECFF] p-2">
                      <p className="font-bold tabular-nums text-[#5B38F5]">{ev.checked_in}</p>
                      <p className="text-[10px] text-[#5B38F5]">In</p>
                    </div>
                    <div className="rounded-lg bg-[#ECFDF5] p-2">
                      <p className="font-bold tabular-nums text-[#0F8A5F]">{formatINR(ev.net_revenue_paise)}</p>
                      <p className="text-[10px] text-[#0B6646]">Net</p>
                    </div>
                  </div>
                </div>
              )}
            />
          </CardContent>
        </BentoTile>
      </BentoGrid>
    </div>
  );
}
