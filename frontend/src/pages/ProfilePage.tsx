import { useState, type FormEvent } from 'react';
import {
  CalendarDays,
  CheckCircle2,
  Hash,
  LockKeyhole,
  Mail,
  Shield,
  UserCheck,
  Loader2,
} from 'lucide-react';
import { toast } from 'sonner';
import { useAuth } from '@/features/auth/AuthContext';
import { BentoGrid, BentoTile } from '@/components/ui/BentoGrid';
import { StatusBadge } from '@/components/ui/Badge';
import { PageHeader } from '@/components/ui/Feedback';
import { formatDateTime } from '@/lib/format';

export function ProfilePage() {
  const { user, setPassword } = useAuth();

  const [password, setPasswordValue] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [isSaving, setIsSaving] = useState(false);

  if (!user) return null;

  const handleSetPassword = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();

    if (password !== confirmPassword) {
      toast.error('Passwords do not match.');
      return;
    }

    if (!password.trim()) {
      toast.error('Please enter a password.');
      return;
    }

    try {
      setIsSaving(true);

      await setPassword(password);

      setPasswordValue('');
      setConfirmPassword('');

      toast.success('Password set successfully! You can now log in using your email and password.');
    } catch (error) {
      const message =
        error instanceof Error ? error.message : 'Unable to set password. Please try again.';

      toast.error(message);
    } finally {
      setIsSaving(false);
    }
  };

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
            <div className="flex min-w-0 items-center gap-4">
              <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl bg-[#F1ECFF] font-display text-2xl font-extrabold text-[#6D4AFF] ring-1 ring-[#D7CAFF]">
                {user.full_name.charAt(0).toUpperCase()}
              </span>

              <div className="min-w-0">
                <h2 className="truncate font-display text-xl font-bold text-[#161224]">
                  {user.full_name}
                </h2>
                <p className="mt-0.5 break-all text-sm text-[#5B546D]">
                  {user.email}
                </p>
              </div>
            </div>

            <div className="flex shrink-0 items-center gap-2">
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
          <div className="flex min-w-0 items-start gap-3">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#F1ECFF] text-[#6D4AFF]">
              <Mail className="h-4.5 w-4.5" />
            </span>

            <div className="min-w-0 flex-1">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-[#847C99]">
                Email Address
              </p>
              <p className="mt-1 break-all text-sm font-semibold text-[#161224]">
                {user.email}
              </p>
            </div>
          </div>
        </BentoTile>

        <BentoTile span={6} className="p-5">
          <div className="flex min-w-0 items-start gap-3">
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
          <div className="flex min-w-0 items-start gap-3">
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
          <div className="flex min-w-0 items-start gap-3">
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

        {/* Password Setup Section */}
        <BentoTile span={12} tabletFull className="p-5 sm:p-6">
          <div className="flex items-start gap-3">
            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-[#F1ECFF] text-[#6D4AFF]">
              <LockKeyhole className="h-5 w-5" />
            </span>

            <div className="min-w-0 flex-1">
              <h3 className="font-display text-lg font-bold text-[#161224]">
                Password & Security
              </h3>

              <p className="mt-1 text-sm text-[#847C99]">
                Manage how you securely access your Eventora account.
              </p>
            </div>
          </div>

          {user.has_password ? (
            <div className="mt-5 flex items-center gap-3 rounded-xl border border-[#BBF7D0] bg-[#F0FDF4] p-4">
              <CheckCircle2 className="h-5 w-5 shrink-0 text-[#0F8A5F]" />

              <div>
                <p className="text-sm font-semibold text-[#166534]">
                  Password already configured
                </p>
                <p className="mt-0.5 text-xs text-[#15803D]">
                  You can log in using your email address and password.
                </p>
              </div>
            </div>
          ) : (
            <form onSubmit={handleSetPassword} className="mt-5 space-y-4">
              <div className="rounded-xl border border-[#D7CAFF] bg-[#FAF9FC] p-4">
                <p className="text-sm font-semibold text-[#161224]">
                  Set up your login password
                </p>

                <p className="mt-1 text-xs leading-relaxed text-[#847C99]">
                  Your account currently uses Google sign-in. Set a password
                  to also log in directly using your email address.
                </p>
              </div>

              <div className="space-y-1.5">
                <label
                  htmlFor="new-password"
                  className="text-sm font-semibold text-[#161224]"
                >
                  New Password
                </label>

                <input
                  id="new-password"
                  type="password"
                  autoComplete="new-password"
                  value={password}
                  onChange={(event) => setPasswordValue(event.target.value)}
                  placeholder="Enter your new password"
                  required
                  disabled={isSaving}
                  className="w-full rounded-xl border border-[#E6E2EE] bg-white px-4 py-3 text-sm text-[#161224] outline-none transition placeholder:text-[#A8A1B5] focus:border-[#6D4AFF] focus:ring-2 focus:ring-[#6D4AFF]/10 disabled:opacity-60"
                />
              </div>

              <div className="space-y-1.5">
                <label
                  htmlFor="confirm-password"
                  className="text-sm font-semibold text-[#161224]"
                >
                  Confirm Password
                </label>

                <input
                  id="confirm-password"
                  type="password"
                  autoComplete="new-password"
                  value={confirmPassword}
                  onChange={(event) => setConfirmPassword(event.target.value)}
                  placeholder="Re-enter your password"
                  required
                  disabled={isSaving}
                  className="w-full rounded-xl border border-[#E6E2EE] bg-white px-4 py-3 text-sm text-[#161224] outline-none transition placeholder:text-[#A8A1B5] focus:border-[#6D4AFF] focus:ring-2 focus:ring-[#6D4AFF]/10 disabled:opacity-60"
                />
              </div>

              <button
                type="submit"
                disabled={isSaving || !password || !confirmPassword}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-[#6D4AFF] px-5 py-3 text-sm font-semibold text-white transition hover:bg-[#5938E8] disabled:cursor-not-allowed disabled:opacity-50 sm:w-auto"
              >
                {isSaving ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Setting Password...
                  </>
                ) : (
                  <>
                    <LockKeyhole className="h-4 w-4" />
                    Set Password
                  </>
                )}
              </button>
            </form>
          )}
        </BentoTile>
      </BentoGrid>
    </div>
  );
}