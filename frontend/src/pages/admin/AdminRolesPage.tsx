import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Search, ShieldCheck, UserCheck } from 'lucide-react';
import { listAdminUsers, updateUserRole } from '@/api/admin';
import { StatusBadge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { EmptyState, ErrorBanner, PageHeader, Pagination, Skeleton } from '@/components/ui/Feedback';
import { ResponsiveDataView } from '@/components/ui/ResponsiveDataView';
import { cn, formatDateTime } from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';
import type { UserRead, UserRole } from '@/types/api';

const ROLE_FILTERS: Array<{ label: string; value: UserRole | 'all' }> = [
  { label: 'All users', value: 'all' },
  { label: 'Customers', value: 'customer' },
  { label: 'Organizers', value: 'organizer' },
  { label: 'Admins', value: 'admin' },
];

export function AdminRolesPage() {
  const queryClient = useQueryClient();
  const [searchInput, setSearchInput] = useState('');
  const [debouncedQ, setDebouncedQ] = useState('');
  const [roleFilter, setRoleFilter] = useState<UserRole | 'all'>('all');
  const [page, setPage] = useState(1);

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedQ(searchInput.trim());
      setPage(1);
    }, 250);
    return () => clearTimeout(timer);
  }, [searchInput]);

  const usersQuery = useQuery({
    queryKey: ['admin-users-directory', { q: debouncedQ, roleFilter, page }],
    queryFn: () =>
      listAdminUsers({
        q: debouncedQ || undefined,
        role: roleFilter === 'all' ? undefined : roleFilter,
        page,
        page_size: 20,
      }),
    placeholderData: (prev) => prev,
  });

  const roleMutation = useMutation({
    mutationFn: ({ userId, role }: { userId: number; role: 'customer' | 'organizer' }) =>
      updateUserRole(userId, { role }),
    onSuccess: (updated) => {
      toast.success(`${updated.full_name} is now an ${updated.role}.`);
      queryClient.invalidateQueries({ queryKey: ['admin-users-directory'] });
      queryClient.invalidateQueries({ queryKey: ['admin-users-analytics'] });
      queryClient.invalidateQueries({ queryKey: ['admin-overview'] });
    },
    onError: (err) => toast.error(getErrorMessage(err, 'Could not update role.')),
  });

  const renderAction = (user: UserRead) => {
    if (user.role === 'admin') {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-[#F3F1F7] px-2.5 py-1 text-[11px] font-semibold text-[#5B546D]">
          <ShieldCheck className="h-3.5 w-3.5 text-[#6D4AFF]" />
          Protected
        </span>
      );
    }

    const nextRole = user.role === 'customer' ? 'organizer' : 'customer';
    const isBusy = roleMutation.isPending && roleMutation.variables?.userId === user.id;

    return (
      <Button
        size="sm"
        variant={nextRole === 'organizer' ? 'soft' : 'outline'}
        loading={isBusy}
        onClick={() => roleMutation.mutate({ userId: user.id, role: nextRole })}
      >
        <UserCheck className="h-3.5 w-3.5" />
        {nextRole === 'organizer' ? 'Make Organizer' : 'Make Customer'}
      </Button>
    );
  };

  return (
    <div>
      <PageHeader
        title="Role Management"
        description="Search users by name or email to promote customers to organizers or switch them back."
      />

      {/* Search & Role Filter Bar */}
      <Card className="mb-5 p-4 sm:p-5">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="relative flex-1 max-w-md">
            <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[#847C99]" />
            <input
              type="search"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="Search by name or email..."
              aria-label="Search users"
              className="h-10 w-full rounded-xl border border-[#E6E2EE] bg-[#FAF9FC] pl-10 pr-4 text-sm text-[#161224] placeholder:text-[#847C99] transition-all focus:border-[#6D4AFF] focus:bg-white focus:outline-none focus:ring-3 focus:ring-[#F1ECFF]"
            />
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {ROLE_FILTERS.map((opt) => (
              <button
                key={opt.value}
                type="button"
                onClick={() => {
                  setRoleFilter(opt.value);
                  setPage(1);
                }}
                className={cn(
                  'rounded-full px-3.5 py-1.5 text-xs font-semibold transition-all duration-150',
                  roleFilter === opt.value
                    ? 'bg-[#6D4AFF] text-white shadow-xs'
                    : 'border border-[#E6E2EE] bg-white text-[#5B546D] hover:border-[#D7CAFF] hover:text-[#161224]',
                )}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>
      </Card>

      {usersQuery.isError && (
        <ErrorBanner
          message={getErrorMessage(usersQuery.error)}
          onRetry={() => usersQuery.refetch()}
          className="mb-5"
        />
      )}

      <Card>
        <CardHeader
          title="User Directory"
          description={
            usersQuery.data
              ? `${usersQuery.data.total} matching ${usersQuery.data.total === 1 ? 'account' : 'accounts'}`
              : 'Loading accounts...'
          }
        />
        <CardContent>
          {usersQuery.isLoading ? (
            <div className="space-y-3">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-14" />
              ))}
            </div>
          ) : (
            <ResponsiveDataView
              data={usersQuery.data?.items ?? []}
              keyExtractor={(u) => u.id}
              empty={
                <EmptyState
                  title="No users match your search"
                  description="Try a different name, email address, or role filter."
                />
              }
              columns={[
                {
                  key: 'user',
                  header: 'User',
                  render: (u) => (
                    <div className="flex items-center gap-3 min-w-0">
                      <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#F1ECFF] text-xs font-bold text-[#6D4AFF]">
                        {u.full_name.charAt(0).toUpperCase()}
                      </span>
                      <div className="min-w-0">
                        <p className="truncate font-semibold text-[#161224]">{u.full_name}</p>
                        <p className="truncate text-xs text-[#5B546D]">{u.email}</p>
                      </div>
                    </div>
                  ),
                },
                {
                  key: 'role',
                  header: 'Current Role',
                  render: (u) => <StatusBadge status={u.role} />,
                },
                {
                  key: 'status',
                  header: 'Status',
                  render: (u) => (
                    <span
                      className={cn(
                        'text-xs font-semibold',
                        u.is_active ? 'text-[#0F8A5F]' : 'text-[#C93654]',
                      )}
                    >
                      {u.is_active ? 'Active' : 'Disabled'}
                    </span>
                  ),
                },
                {
                  key: 'joined',
                  header: 'Joined',
                  render: (u) => (
                    <span className="text-xs text-[#847C99]">{formatDateTime(u.created_at)}</span>
                  ),
                },
                {
                  key: 'action',
                  header: 'Change Role',
                  align: 'right',
                  render: renderAction,
                },
              ]}
              renderMobileCard={(u) => (
                <div className="space-y-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-center gap-3 min-w-0">
                      <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#F1ECFF] text-xs font-bold text-[#6D4AFF]">
                        {u.full_name.charAt(0).toUpperCase()}
                      </span>
                      <div className="min-w-0">
                        <p className="truncate font-display text-sm font-bold text-[#161224]">
                          {u.full_name}
                        </p>
                        <p className="break-all text-xs text-[#5B546D]">{u.email}</p>
                      </div>
                    </div>
                    <StatusBadge status={u.role} />
                  </div>
                  <div className="flex items-center justify-between gap-2 border-t border-[#F1EEF6] pt-2.5">
                    <span className="text-[11px] text-[#847C99]">
                      Joined {formatDateTime(u.created_at)}
                    </span>
                    {renderAction(u)}
                  </div>
                </div>
              )}
            />
          )}

          {usersQuery.data && (
            <Pagination
              page={usersQuery.data.page}
              pageSize={usersQuery.data.page_size}
              total={usersQuery.data.total}
              onPageChange={setPage}
            />
          )}
        </CardContent>
      </Card>
    </div>
  );
}
