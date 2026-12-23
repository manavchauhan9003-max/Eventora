import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { toast } from 'sonner';
import { ArrowLeft, Loader2 } from 'lucide-react';
import { useAuth } from '@/features/auth/AuthContext';
import { BrandLogo } from '@/components/layout/PublicLayout';
import { Button } from '@/components/ui/Button';
import { ErrorBanner } from '@/components/ui/Feedback';
import { getErrorMessage, parseApiError } from '@/lib/errors';
import { getHomePathForRole } from '@/lib/format';

const OAUTH_ERROR_MESSAGES: Record<string, string> = {
  oauth_cancelled: 'Google sign-in was cancelled. No changes were made to your account.',
  account_exists_link_required:
    'An Eventora account already exists for this email address. Please sign in with your email and password.',
  invalid_state:
    'Your Google sign-in session expired or could not be verified. Please try again.',
  invalid_code:
    'This Google sign-in link is invalid or has expired. Please try signing in again.',
  provider_error:
    'Google could not complete sign-in right now. Please try again in a moment.',
  account_disabled:
    'This account has been disabled. Please contact Eventora support for assistance.',
};

function getOAuthErrorMessage(code: string | null): string {
  if (code && code in OAUTH_ERROR_MESSAGES) {
    return OAUTH_ERROR_MESSAGES[code];
  }
  return 'Unable to complete Google sign-in. Please try again.';
}

export function GoogleCallbackPage() {
  const { loginWithGoogleCode } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  // Capture query params once so stripping browser history does not drop them on StrictMode remount.
  const initialParamsRef = useRef<{ code: string | null; error: string | null } | null>(null);
  if (initialParamsRef.current === null) {
    initialParamsRef.current = {
      code: searchParams.get('code'),
      error: searchParams.get('error'),
    };
  }

  useEffect(() => {
    // Immediately scrub sensitive OAuth query parameters from the URL and history entry.
    if (window.location.search) {
      window.history.replaceState(window.history.state, '', window.location.pathname);
    }

    const { code, error } = initialParamsRef.current!;

    if (error) {
      setErrorMessage(getOAuthErrorMessage(error));
      return;
    }

    if (!code) {
      setErrorMessage(getOAuthErrorMessage('invalid_code'));
      return;
    }

    let active = true;
    loginWithGoogleCode(code)
      .then((authenticatedUser) => {
        if (!active) return;
        toast.success(`Welcome back, ${authenticatedUser.full_name}!`);
        navigate(getHomePathForRole(authenticatedUser.role), { replace: true });
      })
      .catch((err) => {
        if (!active) return;
        const parsed = parseApiError(err);
        if (parsed.status === 403) {
          setErrorMessage(OAUTH_ERROR_MESSAGES.account_disabled);
        } else if (parsed.status === 401) {
          setErrorMessage(OAUTH_ERROR_MESSAGES.invalid_code);
        } else {
          setErrorMessage(getErrorMessage(err, 'Unable to complete Google sign-in. Please try again.'));
        }
      });

    return () => {
      active = false;
    };
  }, [loginWithGoogleCode, navigate]);

  return (
    <main className="ambient-lavender flex min-h-dvh items-center justify-center px-4 py-8 sm:px-6">
      <div className="mx-auto w-full max-w-[460px] bento-card p-7 sm:p-9">
        <BrandLogo className="mb-7" />

        {errorMessage ? (
          <>
            <h1 className="font-display text-2xl font-extrabold tracking-tight text-[#161224]">
              Google sign-in failed
            </h1>
            <p className="mt-1.5 text-sm text-[#5B546D]">
              We couldn&apos;t sign you in with your Google account.
            </p>
            <ErrorBanner message={errorMessage} className="mt-5" />
            <div className="mt-6">
              <Link to="/login" replace className="block">
                <Button variant="primary" size="lg" fullWidth>
                  <ArrowLeft className="h-4 w-4" />
                  Back to sign in
                </Button>
              </Link>
            </div>
          </>
        ) : (
          <div className="flex flex-col items-center py-6 text-center" role="status" aria-live="polite">
            <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-[#F1ECFF]">
              <Loader2 className="h-6 w-6 animate-spin text-[#6D4AFF]" />
            </div>
            <h1 className="mt-5 font-display text-xl font-bold tracking-tight text-[#161224]">
              Completing Google sign-in
            </h1>
            <p className="mt-1.5 text-sm text-[#5B546D]">
              Please wait while we verify your Eventora session...
            </p>
          </div>
        )}
      </div>
    </main>
  );
}
