import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { ArrowRight, Shield, UserCheck, Users } from 'lucide-react';
import { getAdminUsersAnalytics } from '@/api/admin';
import { AnalyticsFilterBar, type AnalyticsFilterState } from '@/components/shared/AnalyticsFilterBar';
import { BentoGrid, BentoTile } from '@/components/ui/BentoGrid';
import { Button } from '@/components/ui/Button';
import { CardContent, CardHeader, StatCard } from '@/components/ui/Card';
import { ErrorBanner, PageHeader, Skeleton } from '@/components/ui/Feedback';
import { formatNumber, formatShortDate } from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';

export function AdminUsersPage() {
  const [filters, setFilters] = useState<AnalyticsFilterState>({
    date_from: '',
    date_to: '',
    timezone: 'Asia/Kolkata',
    group_by: 'day',
  });

  const query = useQuery({
    queryKey: ['admin-users-analytics', filters],
    queryFn: () =>
      getAdminUsersAnalytics({
        date_from: filters.date_from || undefined,
        date_to: filters.date_to || undefined,
        timezone: filters.timezone,
        group_by: filters.group_by,
      }),
  });

  const data = query.data;
  const chartData = (data?.registrations ?? []).map((p) => ({
    label: formatShortDate(p.period),
    Registrations: p.count,
  }));

  return (
    <div>
      <PageHeader
        title="Users Overview"
        description="Track account growth and role distribution across Eventora."
        actions={
          <Link to="/admin/roles">
            <Button size="sm">
              <Shield className="h-4 w-4" />
              Manage Roles
            </Button>
          </Link>
        }
      />

      <AnalyticsFilterBar value={filters} onChange={setFilters} />

      {query.isError && (
        <ErrorBanner message={getErrorMessage(query.error)} className="mb-5" />
      )}

      {query.isLoading || !data ? (
        <div className="mb-5 grid grid-cols-2 gap-4 lg:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-28 rounded-2xl" />
          ))}
        </div>
      ) : (
        <div className="mb-5 grid grid-cols-2 gap-4 lg:grid-cols-4">
          <StatCard featured label="Total Users" value={formatNumber(data.total)} icon={<Users className="h-5 w-5" />} tone="indigo" />
          <StatCard label="Active" value={formatNumber(data.active)} sublabel={`${data.inactive} inactive`} icon={<UserCheck className="h-5 w-5" />} tone="emerald" />
          <StatCard label="Customers" value={formatNumber(data.by_role.customer ?? 0)} icon={<Users className="h-5 w-5" />} tone="slate" />
          <StatCard
            label="Org / Admin"
            value={`${data.by_role.organizer ?? 0} / ${data.by_role.admin ?? 0}`}
            icon={<Shield className="h-5 w-5" />}
            tone="amber"
          />
        </div>
      )}

      <BentoGrid>
        <BentoTile span={8} tabletFull>
          <CardHeader title="New Registrations Trend" />
          <CardContent className="h-72">
            {chartData.length === 0 ? (
              <div className="flex h-full items-center justify-center text-sm text-[#847C99]">
                No registrations in this period.
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={chartData}>
                  <defs>
                    <linearGradient id="usrRegFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#6D4AFF" stopOpacity={0.22} />
                      <stop offset="95%" stopColor="#6D4AFF" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="#EFEBF5" vertical={false} />
                  <XAxis dataKey="label" tick={{ fontSize: 11, fill: '#847C99' }} axisLine={false} tickLine={false} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: '#847C99' }} axisLine={false} tickLine={false} />
                  <Tooltip contentStyle={{ borderRadius: 12, borderColor: '#E6E2EE', fontSize: 12 }} />
                  <Area type="monotone" dataKey="Registrations" stroke="#6D4AFF" fill="url(#usrRegFill)" strokeWidth={2} />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </CardContent>
        </BentoTile>

        <BentoTile span={4} tabletFull className="flex flex-col justify-between p-6 bg-gradient-to-br from-white to-[#F6F3FF] border-[#D7CAFF]">
          <div>
            <span className="flex h-11 w-11 items-center justify-center rounded-2xl bg-[#F1ECFF] text-[#6D4AFF]">
              <Shield className="h-5 w-5" />
            </span>
            <h3 className="mt-4 font-display text-lg font-bold text-[#161224]">
              Role Management
            </h3>
            <p className="mt-1.5 text-sm leading-relaxed text-[#5B546D]">
              Search accounts by name or email to promote customers to organizers or revert them in
              one click.
            </p>
          </div>
          <Link to="/admin/roles" className="mt-6 block">
            <Button fullWidth>
              Open Role Management
              <ArrowRight className="h-4 w-4" />
            </Button>
          </Link>
        </BentoTile>
      </BentoGrid>
    </div>
  );
}
