import { useEffect, useState } from 'react';
import { useLocation } from 'react-router-dom';
import {
  CalendarDays,
  CheckCircle2,
  Hash,
  Info,
  Link2,
  Mail,
  Shield,
  UserCheck,
} from 'lucide-react';
import { useAuth } from '@/features/auth/AuthContext';
import { startGoogleLink } from '@/api/auth';
import { BentoGrid, BentoTile } from '@/components/ui/BentoGrid';
import { StatusBadge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { ErrorBanner, PageHeader } from '@/components/ui/Feedback';
import { GoogleIcon } from '@/pages/auth/GoogleAuthSection';
import { getErrorMessage, parseApiError } from '@/lib/errors';
import { formatDateTime } from '@/lib/format';

export function ProfilePage() {
  const { user } = useAuth();
  const location = useLocation();
  const [googleConfirmedLinked] = useState(() =>
    Boolean((location.state as { googleLinked?: boolean } | null)?.googleLinked),
  );
  const [isLinkingGoogle, setIsLinkingGoogle] = useState(false);
  const [linkError, setLinkError] = useState<string | null>(null);

  useEffect(() => {
    const state = location.state as { googleLinked?: boolean } | null;
    if (state?.googleLinked) {
      // Clear transient navigation state so a later back/forward does not re-trigger it.
      window.history.replaceState(
        { ...(window.history.state as Record<string, unknown> | null), usr: null },
        '',
        window.location.pathname,
      );
    }
  }, [location.state]);

  if (!user) return null;

  const handleConnectGoogle = async () => {
    setLinkError(null);
    setIsLinkingGoogle(true);
    try {
      const { authorization_url } = await startGoogleLink();
      let parsedUrl: URL;
      try {
        parsedUrl = new URL(authorization_url);
      } catch {
        throw new Error('Received an invalid authorization URL from the server.');
      }
      if (parsedUrl.protocol !== 'https:') {
        throw new Error('Refusing to redirect to a non-HTTPS authorization URL.');
      }
      window.location.assign(parsedUrl.toString());
    } catch (err) {
      const parsed = parseApiError(err);
      if (parsed.status === 409) {
        // The /link/start 409 response returns only a plain detail string with no machine-readable
        // error code distinguishing current-user vs. other-account conflicts, so keep status unavailable.
        setLinkError(
          'Unable to start linking because a Google account is already linked. The server did not confirm whether it is linked to this account or another Eventora account.',
        );
      } else {
        setLinkError(getErrorMessage(err, 'Unable to start Google account linking.'));
      }
      setIsLinkingGoogle(false);
    }
  };

  return (
    <div className="mx-auto max-w-4xl px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
      <PageHeader
        title="My Profile"
        description="Account details and settings synced from your active Eventora session."
      />

      <section aria-labelledby="account-info-heading">
        <h2
          id="account-info-heading"
          className="mb-3 text-xs font-semibold uppercase tracking-wider text-[#847C99]"
        >
          Account Information
        </h2>
        <BentoGrid>
          {/* Hero identity tile */}
          <BentoTile span={12} tabletFull className="p-5 sm:p-6">
            <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-center gap-4 min-w-0">
                <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl bg-[#F1ECFF] font-display text-2xl font-extrabold text-[#6D4AFF] ring-1 ring-[#D7CAFF]">
                  {user.full_name.charAt(0).toUpperCase()}
                </span>
                <div className="min-w-0">
                  <h3 className="truncate font-display text-xl font-bold text-[#161224]">
                    {user.full_name}
                  </h3>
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
      </section>

      <section aria-labelledby="account-settings-heading" className="mt-8">
        <h2
          id="account-settings-heading"
          className="mb-3 text-xs font-semibold uppercase tracking-wider text-[#847C99]"
        >
          Account Settings
        </h2>
        <BentoGrid>
          <BentoTile span={12} tabletFull className="p-5 sm:p-6">
            <div className="flex items-center gap-2.5">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#F1ECFF] text-[#6D4AFF]">
                <Link2 className="h-4 w-4" />
              </span>
              <div>
                <h3 className="font-display text-base font-bold text-[#161224]">
                  Connected Accounts
                </h3>
                <p className="text-xs text-[#5B546D]">
                  Link external sign-in providers to your existing Eventora account.
                </p>
              </div>
            </div>

            {linkError && <ErrorBanner message={linkError} className="mt-4" />}

            <div className="mt-5 flex flex-col gap-4 rounded-xl border border-[#E6E2EE] bg-white/80 p-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-start gap-3 min-w-0">
                <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-[#E6E2EE] bg-white">
                  <GoogleIcon />
                </span>
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="text-sm font-semibold text-[#161224]">Google</p>
                    {googleConfirmedLinked ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-[#ECFDF5] px-2.5 py-0.5 text-[11px] font-semibold text-[#0F8A5F]">
                        <CheckCircle2 className="h-3 w-3" />
                        Connected
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-full bg-[#F3F1F7] px-2.5 py-0.5 text-[11px] font-semibold text-[#5B546D]">
                        Status unavailable
                      </span>
                    )}
                  </div>
                  <p className="mt-0.5 text-xs text-[#5B546D]">
                    {googleConfirmedLinked
                      ? 'Your Google account is confirmed as linked to this Eventora account.'
                      : 'Sign in with Google using this same Eventora account.'}
                  </p>
                </div>
              </div>

              <div className="shrink-0">
                {googleConfirmedLinked ? (
                  <Button variant="outline" size="sm" disabled>
                    Connected
                  </Button>
                ) : (
                  <Button
                    variant="outline"
                    size="md"
                    loading={isLinkingGoogle}
                    onClick={handleConnectGoogle}
                  >
                    {!isLinkingGoogle && <GoogleIcon />}
                    Connect Google
                  </Button>
                )}
              </div>
            </div>

            {!googleConfirmedLinked && (
              <p className="mt-3 flex items-start gap-1.5 text-xs text-[#847C99]">
                <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>
                  Current API responses do not expose linked OAuth provider status. Clicking
                  &ldquo;Connect Google&rdquo; starts Google verification with the server.
                </span>
              </p>
            )}
          </BentoTile>
        </BentoGrid>
      </section>
    </div>
  );
}
