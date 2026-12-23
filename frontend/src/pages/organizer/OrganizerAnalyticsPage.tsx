import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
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
import {
  CalendarDays,
  CalendarPlus,
  CheckCircle2,
  IndianRupee,
  RotateCcw,
  Ticket,
  TrendingUp,
} from 'lucide-react';
import {
  getOrganizerBookings,
  getOrganizerCheckIns,
  getOrganizerEventsPerf,
  getOrganizerOverview,
  getOrganizerRevenue,
  getOrganizerTicketSales,
} from '@/api/organizerAnalytics';
import { listMyEvents } from '@/api/events';
import {
  AnalyticsFilterBar,
  type AnalyticsFilterState,
} from '@/components/shared/AnalyticsFilterBar';
import { BentoGrid, BentoTile } from '@/components/ui/BentoGrid';
import { StatusBadge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { CardContent, CardHeader, StatCard } from '@/components/ui/Card';
import { Select } from '@/components/ui/FormControls';
import { ErrorBanner, PageHeader, Skeleton } from '@/components/ui/Feedback';
import { ResponsiveDataView } from '@/components/ui/ResponsiveDataView';
import { formatINR, formatNumber, formatPercent, formatShortDate } from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';

export function OrganizerAnalyticsPage() {
  const [filters, setFilters] = useState<AnalyticsFilterState>({
    date_from: '',
    date_to: '',
    timezone: 'Asia/Kolkata',
    group_by: 'day',
  });
  const [eventId, setEventId] = useState<string>('');

  const myEventsQuery = useQuery({
    queryKey: ['my-events', 'all', 1],
    queryFn: () => listMyEvents({ page: 1, page_size: 100 }),
  });

  const sharedParams = {
    date_from: filters.date_from || undefined,
    date_to: filters.date_to || undefined,
    timezone: filters.timezone,
    event_id: eventId ? Number(eventId) : undefined,
  };

  const overviewQuery = useQuery({
    queryKey: ['org-analytics-overview', sharedParams],
    queryFn: () => getOrganizerOverview(sharedParams),
  });

  const revenueQuery = useQuery({
    queryKey: ['org-analytics-revenue', sharedParams, filters.group_by],
    queryFn: () => getOrganizerRevenue({ ...sharedParams, group_by: filters.group_by }),
  });

  const bookingsQuery = useQuery({
    queryKey: ['org-analytics-bookings', sharedParams, filters.group_by],
    queryFn: () => getOrganizerBookings({ ...sharedParams, group_by: filters.group_by }),
  });

  const eventsPerfQuery = useQuery({
    queryKey: ['org-analytics-events'],
    queryFn: () => getOrganizerEventsPerf(1, 20),
  });

  const ticketSalesQuery = useQuery({
    queryKey: ['org-analytics-ticket-sales', eventId],
    queryFn: () =>
      getOrganizerTicketSales({
        event_id: eventId ? Number(eventId) : undefined,
        page: 1,
        page_size: 20,
      }),
  });

  const checkInsQuery = useQuery({
    queryKey: ['org-analytics-check-ins', eventId],
    queryFn: () =>
      getOrganizerCheckIns({
        event_id: eventId ? Number(eventId) : undefined,
        page: 1,
        page_size: 20,
      }),
  });

  const ov = overviewQuery.data;

  const revenueTrendData = (revenueQuery.data?.trend ?? []).map((p) => ({
    label: formatShortDate(p.period),
    Gross: Math.round(p.gross_paise / 100),
    Net: Math.round(p.net_paise / 100),
  }));

  const bookingTrendData = (bookingsQuery.data?.trend ?? []).map((p) => ({
    label: formatShortDate(p.period),
    Confirmed: p.confirmed,
    Cancelled: p.cancelled,
    Expired: p.expired,
  }));

  const attendancePct = checkInsQuery.data?.totals.check_in_percent ?? 0;

  return (
    <div>
      <PageHeader
        title="Organizer Analytics"
        description="Revenue, bookings, ticket inventory, and gate check-in performance for your events."
        actions={
          <Link to="/organizer/events/new">
            <Button size="sm">
              <CalendarPlus className="h-4 w-4" />
              Create Event
            </Button>
          </Link>
        }
      />

      <AnalyticsFilterBar
        value={filters}
        onChange={setFilters}
        extra={
          <Select
            label="Event filter"
            value={eventId}
            onChange={(e) => setEventId(e.target.value)}
          >
            <option value="">All my events</option>
            {(myEventsQuery.data?.items ?? []).map((ev) => (
              <option key={ev.id} value={ev.id}>
                {ev.title}
              </option>
            ))}
          </Select>
        }
      />

      {overviewQuery.isError && (
        <ErrorBanner message={getErrorMessage(overviewQuery.error)} className="mb-6" />
      )}

      {/* Bento KPI Grid */}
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
            sublabel={`Gross ${formatINR(ov.revenue.gross_paise)} · Refunded ${formatINR(ov.revenue.refunded_paise)}`}
            icon={<IndianRupee className="h-5 w-5" />}
            tone="indigo"
          />
          <StatCard
            label="Tickets Sold"
            value={formatNumber(ov.tickets_sold)}
            sublabel={`${ov.confirmed_bookings} confirmed of ${ov.total_bookings} bookings`}
            icon={<Ticket className="h-5 w-5" />}
            tone="emerald"
          />
          <StatCard
            label="Events"
            value={`${ov.published_events} / ${ov.total_events}`}
            sublabel="Published / total events"
            icon={<CalendarDays className="h-5 w-5" />}
            tone="slate"
          />
          <StatCard
            label="Pending Refunds"
            value={formatINR(ov.pending_refunds_paise)}
            sublabel={`Conversion ${formatPercent(bookingsQuery.data?.conversion_percent)}`}
            icon={<RotateCcw className="h-5 w-5" />}
            tone={ov.pending_refunds_paise > 0 ? 'amber' : 'slate'}
          />
        </div>
      )}

      {/* Asymmetric Bento Charts + Attendance Row */}
      <BentoGrid className="mb-5">
        <BentoTile span={7} tabletFull>
          <CardHeader
            title="Revenue Trend (INR)"
            description="Gross captured vs. net revenue after refunds"
            action={<TrendingUp className="h-4 w-4 text-[#6D4AFF]" />}
          />
          <CardContent className="h-72">
            {revenueTrendData.length === 0 ? (
              <div className="flex h-full items-center justify-center text-sm text-[#847C99]">
                No revenue data in this period.
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={revenueTrendData}>
                  <defs>
                    <linearGradient id="orgGrossFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#6D4AFF" stopOpacity={0.2} />
                      <stop offset="95%" stopColor="#6D4AFF" stopOpacity={0} />
                    </linearGradient>
                    <linearGradient id="orgNetFill" x1="0" y1="0" x2="0" y2="1">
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
                  <Area type="monotone" dataKey="Gross" stroke="#6D4AFF" fill="url(#orgGrossFill)" strokeWidth={2} />
                  <Area type="monotone" dataKey="Net" stroke="#0F8A5F" fill="url(#orgNetFill)" strokeWidth={2} />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </BentoTile>

        <BentoTile span={5} tabletFull>
          <CardHeader
            title="Bookings Trend"
            description={
              bookingsQuery.data
                ? `${bookingsQuery.data.total} total · ${formatPercent(bookingsQuery.data.conversion_percent)} conversion`
                : 'Confirmed, cancelled & expired'
            }
          />
          <CardContent className="h-72">
            {bookingTrendData.length === 0 ? (
              <div className="flex h-full items-center justify-center text-sm text-[#847C99]">
                No booking data in this period.
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={bookingTrendData}>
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

        {/* Attendance Tile */}
        <BentoTile span={4}>
          <CardHeader
            title="Check-in Rate"
            action={<CheckCircle2 className="h-4 w-4 text-[#6D4AFF]" />}
          />
          <CardContent>
            {checkInsQuery.data ? (
              <div className="space-y-4">
                <div className="rounded-2xl border border-[#D7CAFF] bg-[#F6F3FF] p-5 text-center">
                  <p className="text-[11px] font-bold uppercase tracking-widest text-[#6D4AFF]">
                    Attendance
                  </p>
                  <p className="mt-1 font-display text-4xl font-extrabold text-[#161224] tabular-nums">
                    {formatPercent(checkInsQuery.data.totals.check_in_percent)}
                  </p>
                  <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-white">
                    <div
                      className="h-full rounded-full bg-[#6D4AFF] transition-all duration-500"
                      style={{ width: `${Math.max(0, Math.min(100, attendancePct ?? 0))}%` }}
                    />
                  </div>
                </div>
                <div className="grid grid-cols-3 gap-2 text-center text-xs">
                  <div className="rounded-xl bg-[#FAF9FC] p-2.5 border border-[#F1EEF6]">
                    <p className="font-display text-base font-bold text-[#161224] tabular-nums">
                      {checkInsQuery.data.totals.issued}
                    </p>
                    <p className="text-[#847C99]">Issued</p>
                  </div>
                  <div className="rounded-xl bg-[#ECFDF5] p-2.5">
                    <p className="font-display text-base font-bold text-[#0F8A5F] tabular-nums">
                      {checkInsQuery.data.totals.checked_in}
                    </p>
                    <p className="text-[#0B6646]">Admitted</p>
                  </div>
                  <div className="rounded-xl bg-[#FFFBEB] p-2.5">
                    <p className="font-display text-base font-bold text-[#B46A08] tabular-nums">
                      {checkInsQuery.data.totals.not_checked_in}
                    </p>
                    <p className="text-[#925406]">Remaining</p>
                  </div>
                </div>
              </div>
            ) : (
              <Skeleton className="h-44 rounded-2xl" />
            )}
          </CardContent>
        </BentoTile>

        {/* Event Performance */}
        <BentoTile span={8} tabletFull>
          <CardHeader title="Event Performance" description="Live sales and net revenue per event." />
          <CardContent>
            <ResponsiveDataView
              data={eventsPerfQuery.data?.items ?? []}
              keyExtractor={(ev) => ev.event_id}
              empty={<p className="py-8 text-center text-sm text-[#847C99]">No events yet.</p>}
              columns={[
                {
                  key: 'event',
                  header: 'Event',
                  render: (ev) => (
                    <Link
                      to={`/organizer/events/${ev.event_id}`}
                      className="font-semibold text-[#161224] hover:text-[#6D4AFF]"
                    >
                      {ev.title}
                    </Link>
                  ),
                },
                {
                  key: 'status',
                  header: 'Status',
                  render: (ev) => <StatusBadge status={ev.status} />,
                },
                {
                  key: 'sold',
                  header: 'Sold',
                  align: 'right',
                  render: (ev) => <span className="tabular-nums">{ev.tickets_sold}</span>,
                },
                {
                  key: 'checkin',
                  header: 'Checked In',
                  align: 'right',
                  render: (ev) => <span className="tabular-nums">{ev.checked_in}</span>,
                },
                {
                  key: 'revenue',
                  header: 'Net Revenue',
                  align: 'right',
                  render: (ev) => (
                    <span className="font-bold tabular-nums text-[#161224]">
                      {formatINR(ev.net_revenue_paise)}
                    </span>
                  ),
                },
              ]}
              renderMobileCard={(ev) => (
                <div className="space-y-2.5">
                  <div className="flex items-start justify-between gap-2">
                    <Link
                      to={`/organizer/events/${ev.event_id}`}
                      className="font-display text-sm font-bold text-[#161224]"
                    >
                      {ev.title}
                    </Link>
                    <StatusBadge status={ev.status} />
                  </div>
                  <div className="grid grid-cols-3 gap-2 text-xs">
                    <div>
                      <p className="text-[#847C99]">Sold</p>
                      <p className="font-semibold tabular-nums">{ev.tickets_sold}</p>
                    </div>
                    <div>
                      <p className="text-[#847C99]">Checked in</p>
                      <p className="font-semibold tabular-nums">{ev.checked_in}</p>
                    </div>
                    <div className="text-right">
                      <p className="text-[#847C99]">Net rev.</p>
                      <p className="font-bold tabular-nums">{formatINR(ev.net_revenue_paise)}</p>
                    </div>
                  </div>
                </div>
              )}
            />
          </CardContent>
        </BentoTile>

        {/* Ticket Sales Inventory */}
        <BentoTile span={12} tabletFull>
          <CardHeader
            title="Ticket Inventory Breakdown"
            description="Live reserved, sold, and available counts across your ticket tiers."
          />
          <CardContent>
            <ResponsiveDataView
              data={ticketSalesQuery.data?.items ?? []}
              keyExtractor={(row) => row.ticket_type_id}
              empty={
                <p className="py-8 text-center text-sm text-[#847C99]">
                  No ticket sales records yet.
                </p>
              }
              columns={[
                {
                  key: 'event',
                  header: 'Event',
                  render: (row) => <span className="text-[#5B546D]">{row.event_title}</span>,
                },
                {
                  key: 'tier',
                  header: 'Tier',
                  render: (row) => <span className="font-semibold text-[#161224]">{row.name}</span>,
                },
                {
                  key: 'total',
                  header: 'Total',
                  align: 'right',
                  render: (row) => <span className="tabular-nums">{row.quantity_total}</span>,
                },
                {
                  key: 'sold',
                  header: 'Sold',
                  align: 'right',
                  render: (row) => (
                    <span className="font-semibold tabular-nums text-[#0F8A5F]">{row.sold}</span>
                  ),
                },
                {
                  key: 'reserved',
                  header: 'Reserved',
                  align: 'right',
                  render: (row) => (
                    <span className="tabular-nums text-[#B46A08]">{row.reserved}</span>
                  ),
                },
                {
                  key: 'avail',
                  header: 'Available',
                  align: 'right',
                  render: (row) => (
                    <span className="font-bold tabular-nums text-[#161224]">{row.available}</span>
                  ),
                },
              ]}
              renderMobileCard={(row) => (
                <div className="space-y-2">
                  <div>
                    <p className="text-[11px] text-[#847C99]">{row.event_title}</p>
                    <p className="font-display text-sm font-bold text-[#161224]">{row.name}</p>
                  </div>
                  <div className="grid grid-cols-4 gap-2 text-center text-xs">
                    <div className="rounded-lg bg-[#FAF9FC] p-2">
                      <p className="font-bold tabular-nums">{row.quantity_total}</p>
                      <p className="text-[10px] text-[#847C99]">Total</p>
                    </div>
                    <div className="rounded-lg bg-[#ECFDF5] p-2">
                      <p className="font-bold tabular-nums text-[#0F8A5F]">{row.sold}</p>
                      <p className="text-[10px] text-[#0B6646]">Sold</p>
                    </div>
                    <div className="rounded-lg bg-[#FFFBEB] p-2">
                      <p className="font-bold tabular-nums text-[#B46A08]">{row.reserved}</p>
                      <p className="text-[10px] text-[#925406]">Held</p>
                    </div>
                    <div className="rounded-lg bg-[#F1ECFF] p-2">
                      <p className="font-bold tabular-nums text-[#5B38F5]">{row.available}</p>
                      <p className="text-[10px] text-[#5B38F5]">Left</p>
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
