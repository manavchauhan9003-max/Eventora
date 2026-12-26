import { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { toast } from 'sonner';
import { ArrowLeft, Loader2 } from 'lucide-react';
import { useAuth } from '@/features/auth/AuthContext';
import { BrandLogo } from '@/components/layout/PublicLayout';
import { Button } from '@/components/ui/Button';
import { ErrorBanner } from '@/components/ui/Feedback';
import { getErrorMessage, parseApiError } from '@/lib/errors';
import { resolvePostLoginRedirect } from '@/lib/redirect';

const OAUTH_ERROR_MESSAGES: Record<string, string> = {
  oauth_cancelled: 'Google sign-in was cancelled. No changes were made to your account.',
  account_not_registered:
    'No Eventora account is registered with this Google account. Please register first.',
  account_already_registered:
    'An Eventora account already exists with this Google account. Please log in instead.',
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

interface OAuthErrorState {
  code: string | null;
  message: string;
}

function getOAuthErrorMessage(code: string | null): string {
  if (code && code in OAUTH_ERROR_MESSAGES) {
    return OAUTH_ERROR_MESSAGES[code];
  }

  return 'Unable to complete Google sign-in. Please try again.';
}

export function GoogleCallbackPage() {
  const { loginWithGoogleCode } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const [errorState, setErrorState] = useState<OAuthErrorState | null>(null);
  const fromRef = useRef<unknown>((location.state as { from?: unknown } | null)?.from);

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
      setErrorState({ code, message: getOAuthErrorMessage(error) });
      return;
    }

    if (!code) {
      setErrorState({ code: 'invalid_code', message: getOAuthErrorMessage('invalid_code') });
      return;
    }

    let active = true;

    loginWithGoogleCode(code)
      .then((authenticatedUser) => {
        if (!active) return;

        toast.success(`Welcome, ${authenticatedUser.full_name}!`);

        if (!authenticatedUser.has_password) {
          navigate('/set-password', {
            replace: true,
            state: {
              from: resolvePostLoginRedirect(fromRef.current, authenticatedUser.role),
            },
          });
          return;
        }

        navigate(resolvePostLoginRedirect(fromRef.current, authenticatedUser.role), {
          replace: true,
        });
      })
      .catch((err) => {
        if (!active) return;

        const parsed = parseApiError(err);

        if (parsed.status === 403) {
          setErrorState({
            code: 'account_disabled',
            message: OAUTH_ERROR_MESSAGES.account_disabled,
          });
        } else if (parsed.status === 401) {
          setErrorState({
            code: 'invalid_code',
            message: OAUTH_ERROR_MESSAGES.invalid_code,
          });
        } else {
          setErrorState({
            code: null,
            message: getErrorMessage(err, 'Unable to complete Google sign-in. Please try again.'),
          });
        }
      });

    return () => {
      active = false;
    };
  }, [loginWithGoogleCode, navigate]);

  const isNotRegistered = errorState?.code === 'account_not_registered';
  const isAlreadyRegistered = errorState?.code === 'account_already_registered';

  const errorHeading = isNotRegistered
    ? 'Account not registered'
    : isAlreadyRegistered
      ? 'Account already registered'
      : 'Google sign-in failed';

  const errorSubtitle = isNotRegistered
    ? "We couldn't find an Eventora account for this Google account."
    : isAlreadyRegistered
      ? "We couldn't create a new account with this Google account."
      : "We couldn't sign you in with your Google account.";

  return (
    <main className="ambient-lavender flex min-h-dvh items-center justify-center px-4 py-8 sm:px-6">
      <div className="bento-card mx-auto w-full max-w-[460px] p-7 sm:p-9">
        <BrandLogo className="mb-7" />

        {errorState ? (
          <>
            <h1 className="font-display text-2xl font-extrabold tracking-tight text-[#161224]">
              {errorHeading}
            </h1>

            <p className="mt-1.5 text-sm text-[#5B546D]">{errorSubtitle}</p>

            <ErrorBanner message={errorState.message} className="mt-5" />

            <div className="mt-6 space-y-3">
              {isNotRegistered ? (
                <>
                  <Link to="/register" replace className="block">
                    <Button variant="primary" size="lg" fullWidth>
                      Go to Register
                    </Button>
                  </Link>

                  <Link
                    to="/login"
                    replace
                    className="block text-center text-sm font-medium text-[#5B546D] hover:text-[#161224]"
                  >
                    Back to sign in
                  </Link>
                </>
              ) : (
                <Link to="/login" replace className="block">
                  <Button variant="primary" size="lg" fullWidth>
                    <ArrowLeft className="h-4 w-4" />
                    {isAlreadyRegistered ? 'Go to Login' : 'Back to sign in'}
                  </Button>
                </Link>
              )}
            </div>
          </>
        ) : (
          <div
            className="flex flex-col items-center py-6 text-center"
            role="status"
            aria-live="polite"
          >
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