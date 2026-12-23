import { CalendarDays, Hash, Mail, Shield, UserCheck } from 'lucide-react';
import { useAuth } from '@/features/auth/AuthContext';
import { BentoGrid, BentoTile } from '@/components/ui/BentoGrid';
import { StatusBadge } from '@/components/ui/Badge';
import { PageHeader } from '@/components/ui/Feedback';
import { formatDateTime } from '@/lib/format';

export function ProfilePage() {
  const { user } = useAuth();
  if (!user) return null;

  return (
    <div className="mx-auto max-w-4xl px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
      <PageHeader
        title="My Profile"
        description="Account details synced from your active Eventora session."
      />

      <BentoGrid>
        {/* Hero identity tile */}
        <BentoTile span={12} tabletFull className="p-5 sm:p-6">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-center gap-4 min-w-0">
              <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl bg-[#F1ECFF] font-display text-2xl font-extrabold text-[#6D4AFF] ring-1 ring-[#D7CAFF]">
                {user.full_name.charAt(0).toUpperCase()}
              </span>
              <div className="min-w-0">
                <h2 className="truncate font-display text-xl font-bold text-[#161224]">
                  {user.full_name}
                </h2>
                <p className="mt-0.5 break-all text-sm text-[#5B546D]">{user.email}</p>
              </div>
            </div>
            <div className="flex items-center gap-2 shrink-0">
              <StatusBadge status={user.role} className="px-3 py-1 text-xs" />
              <span className="inline-flex items-center gap-1 rounded-full bg-[#F3F1F7] px-2.5 py-1 font-mono text-xs font-medium text-[#5B546D]">
                <Hash className="h-3 w-3" />
                {user.id}
              </span>
            </div>
          </div>
        </BentoTile>

        {/* Detail Bento tiles */}
        <BentoTile span={6} className="p-5">
          <div className="flex items-start gap-3 min-w-0">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#F1ECFF] text-[#6D4AFF]">
              <Mail className="h-4.5 w-4.5" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-[#847C99]">
                Email Address
              </p>
              <p className="mt-1 break-all text-sm font-semibold text-[#161224]">{user.email}</p>
            </div>
          </div>
        </BentoTile>

        <BentoTile span={6} className="p-5">
          <div className="flex items-start gap-3 min-w-0">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#F3F1F7] text-[#5B546D]">
              <Shield className="h-4.5 w-4.5" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-[#847C99]">
                Role &amp; User ID
              </p>
              <p className="mt-1 text-sm font-semibold capitalize text-[#161224]">
                {user.role} · <span className="font-mono">#{user.id}</span>
              </p>
              <p className="mt-0.5 text-xs text-[#847C99]">
                Share User ID with an admin for organizer promotion.
              </p>
            </div>
          </div>
        </BentoTile>

        <BentoTile span={6} className="p-5">
          <div className="flex items-start gap-3 min-w-0">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#ECFDF5] text-[#0F8A5F]">
              <UserCheck className="h-4.5 w-4.5" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-[#847C99]">
                Account Status
              </p>
              <p className="mt-1 text-sm font-semibold text-[#161224]">
                {user.is_active ? 'Active & verified' : 'Disabled'}
              </p>
            </div>
          </div>
        </BentoTile>

        <BentoTile span={6} className="p-5">
          <div className="flex items-start gap-3 min-w-0">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#F3F1F7] text-[#5B546D]">
              <CalendarDays className="h-4.5 w-4.5" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-[#847C99]">
                Member Since
              </p>
              <p className="mt-1 text-sm font-semibold text-[#161224]">
                {formatDateTime(user.created_at)}
              </p>
            </div>
          </div>
        </BentoTile>
      </BentoGrid>
    </div>
  );
}
