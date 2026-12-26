import { useEffect, useState, type FormEvent } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import { ArrowRight, Loader2, LockKeyhole, ShieldCheck } from 'lucide-react';
import { useAuth } from '@/features/auth/AuthContext';
import { BrandLogo } from '@/components/layout/PublicLayout';
import { Button } from '@/components/ui/Button';
import { getErrorMessage } from '@/lib/errors';
import { resolvePostLoginRedirect } from '@/lib/redirect';

export function SetPasswordPage() {
  const { user, setPassword } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();

  const [password, setPasswordValue] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [isSaving, setIsSaving] = useState(false);

  const redirectTo = (location.state as { from?: unknown } | null)?.from;

  useEffect(() => {
    if (user?.has_password) {
      navigate(resolvePostLoginRedirect(redirectTo, user.role), {
        replace: true,
      });
    }
  }, [user, navigate, redirectTo]);

  if (!user || user.has_password) {
    return null;
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();

    if (password !== confirmPassword) {
      toast.error('Passwords do not match.');
      return;
    }

    try {
      setIsSaving(true);

      await setPassword(password);

      toast.success('Password set successfully! Your account is ready.');

      navigate(resolvePostLoginRedirect(redirectTo, user.role), {
        replace: true,
      });
    } catch (error) {
      toast.error(
        getErrorMessage(error, 'Unable to set your password. Please try again.'),
      );
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <main className="ambient-lavender flex min-h-dvh items-center justify-center px-4 py-8 sm:px-6">
      <div className="bento-card mx-auto w-full max-w-[460px] p-7 sm:p-9">
        <BrandLogo className="mb-8" />

        <div className="mb-6 flex h-14 w-14 items-center justify-center rounded-2xl bg-[#F1ECFF] text-[#6D4AFF]">
          <LockKeyhole className="h-7 w-7" />
        </div>

        <h1 className="font-display text-2xl font-extrabold tracking-tight text-[#161224]">
          Set Your Password
        </h1>

        <p className="mt-2 text-sm leading-relaxed text-[#5B546D]">
          Welcome to Eventora, {user.full_name}! Your Google account is connected.
          Create a password so you can also sign in using your email address.
        </p>

        <div className="mt-5 flex items-center gap-2 rounded-xl border border-[#D7CAFF] bg-[#FAF9FC] p-3">
          <ShieldCheck className="h-5 w-5 shrink-0 text-[#6D4AFF]" />
          <p className="break-all text-xs text-[#5B546D]">{user.email}</p>
        </div>

        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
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
              placeholder="Create a strong password"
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
              placeholder="Enter your password again"
              required
              disabled={isSaving}
              className="w-full rounded-xl border border-[#E6E2EE] bg-white px-4 py-3 text-sm text-[#161224] outline-none transition placeholder:text-[#A8A1B5] focus:border-[#6D4AFF] focus:ring-2 focus:ring-[#6D4AFF]/10 disabled:opacity-60"
            />
          </div>

          <Button
            type="submit"
            variant="primary"
            size="lg"
            fullWidth
            disabled={isSaving || !password || !confirmPassword}
          >
            {isSaving ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Setting Password...
              </>
            ) : (
              <>
                Set Password & Continue
                <ArrowRight className="h-4 w-4" />
              </>
            )}
          </Button>
        </form>

        <p className="mt-6 text-center text-xs leading-relaxed text-[#847C99]">
          Your Google sign-in will continue to work even after setting a password.
        </p>

        <Link
          to="/login"
          className="mt-5 block text-center text-sm font-medium text-[#5B546D] hover:text-[#161224]"
        >
          Back to login
        </Link>
      </div>
    </main>
  );
}