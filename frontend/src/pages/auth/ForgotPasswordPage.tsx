
import { useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, Mail, Send } from 'lucide-react';
import { BrandLogo } from '@/components/layout/PublicLayout';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/FormControls';
import { requestPasswordReset } from '@/api/auth';
import { getErrorMessage } from '@/lib/errors';

export function ForgotPasswordPage() {
  const [email, setEmail] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setIsSubmitting(true);

    try {
      await requestPasswordReset(email.trim());
      setSubmitted(true);
    } catch (err) {
      setError(getErrorMessage(err, 'Unable to process your request. Please try again.'));
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <main className="ambient-lavender flex min-h-dvh items-center justify-center px-4 py-8 sm:px-6">
      <div className="bento-card mx-auto w-full max-w-[460px] p-7 sm:p-9">
        <BrandLogo className="mb-8" />

        <div className="mb-6 flex h-14 w-14 items-center justify-center rounded-2xl bg-[#F1ECFF] text-[#6D4AFF]">
          <Mail className="h-7 w-7" />
        </div>

        {submitted ? (
          <>
            <h1 className="font-display text-2xl font-extrabold tracking-tight text-[#161224]">
              Check your inbox
            </h1>
            <p className="mt-3 text-sm leading-relaxed text-[#5B546D]">
              If an account exists with that email address, you will receive
              password reset instructions shortly. Please check your inbox.
            </p>
            <div className="mt-5 rounded-xl border border-[#D7CAFF] bg-[#FAF9FC] p-3">
              <p className="break-all text-xs text-[#5B546D]">{email}</p>
            </div>
            <Button
              fullWidth
              size="lg"
              className="mt-6"
              onClick={() => {
                setSubmitted(false);
                setEmail('');
              }}
            >
              Try another email
            </Button>
          </>
        ) : (
          <>
            <h1 className="font-display text-2xl font-extrabold tracking-tight text-[#161224]">
              Forgot your password?
            </h1>
            <p className="mt-2 text-sm leading-relaxed text-[#5B546D]">
              No worries. Enter your registered email address and we'll send
              you a link to reset your password.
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
                label="Email address"
                type="email"
                autoComplete="email"
                placeholder="you@example.com"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                required
                disabled={isSubmitting}
              />

              <Button
                type="submit"
                fullWidth
                size="lg"
                loading={isSubmitting}
                disabled={!email.trim()}
              >
                <Send className="h-4 w-4" />
                Send reset link
              </Button>
            </form>
          </>
        )}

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
