
import { useState, type FormEvent } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { ArrowLeft, CheckCircle2, LockKeyhole } from 'lucide-react';
import { BrandLogo } from '@/components/layout/PublicLayout';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/FormControls';
import { resetPassword } from '@/api/auth';
import { getErrorMessage } from '@/lib/errors';

export function ResetPasswordPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();

  const token = searchParams.get('token') ?? '';

  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);

    if (!token) {
      setError('This password reset link is invalid or missing its token.');
      return;
    }

    if (password !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }

    if (password.length < 8) {
      setError('Password must contain at least 8 characters.');
      return;
    }

    try {
      setIsSubmitting(true);
      await resetPassword(token, password);
      navigate('/login', {
        replace: true,
        state: { passwordResetSuccess: true },
      });
    } catch (err) {
      setError(
        getErrorMessage(err, 'Unable to reset your password. The link may have expired.'),
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <main className="ambient-lavender flex min-h-dvh items-center justify-center px-4 py-8 sm:px-6">
      <div className="bento-card mx-auto w-full max-w-[460px] p-7 sm:p-9">
        <BrandLogo className="mb-8" />

        <div className="mb-6 flex h-14 w-14 items-center justify-center rounded-2xl bg-[#F1ECFF] text-[#6D4AFF]">
          {token ? (
            <LockKeyhole className="h-7 w-7" />
          ) : (
            <CheckCircle2 className="h-7 w-7" />
          )}
        </div>

        <h1 className="font-display text-2xl font-extrabold tracking-tight text-[#161224]">
          Reset Your Password
        </h1>

        <p className="mt-2 text-sm leading-relaxed text-[#5B546D]">
          Create a new password for your Eventora account. You'll be able to
          sign in with your email and this password.
        </p>

        {error && (
          <div
            role="alert"
            className="mt-5 rounded-xl border border-[#F2C5CE] bg-[#FFF1F3] p-3 text-sm text-[#B02845]"
          >
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
          <Input
            label="New password"
            type="password"
            autoComplete="new-password"
            placeholder="Create a strong password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
            disabled={isSubmitting || !token}
            hint="At least 8 characters. Your password must also satisfy the account password policy."
          />

          <Input
            label="Confirm new password"
            type="password"
            autoComplete="new-password"
            placeholder="Enter your password again"
            value={confirmPassword}
            onChange={(event) => setConfirmPassword(event.target.value)}
            required
            disabled={isSubmitting || !token}
          />

          <Button
            type="submit"
            fullWidth
            size="lg"
            loading={isSubmitting}
            disabled={!token || !password || !confirmPassword}
          >
            Reset Password
          </Button>
        </form>

        <Link
          to="/login"
          className="mt-6 flex items-center justify-center gap-2 text-sm font-medium text-[#5B546D] hover:text-[#161224]"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to login
        </Link>
      </div>
    </main>
  );
}
