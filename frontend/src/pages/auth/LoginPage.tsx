import { useState } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { toast } from 'sonner';
import { CalendarCheck2, QrCode, ShieldCheck } from 'lucide-react';
import { useAuth } from '@/features/auth/AuthContext';
import { GoogleAuthSection } from './GoogleAuthSection';
import { Input } from '@/components/ui/FormControls';
import { Button } from '@/components/ui/Button';
import { ErrorBanner } from '@/components/ui/Feedback';
import { BrandLogo } from '@/components/layout/PublicLayout';
import { getErrorMessage } from '@/lib/errors';
import { resolvePostLoginRedirect } from '@/lib/redirect';

const loginSchema = z.object({
  email: z.string().trim().email('Enter a valid email address'),
  password: z.string().min(1, 'Password is required'),
});

type LoginForm = z.infer<typeof loginSchema>;

export function LoginPage() {
  const { login, isAuthenticated, user } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [serverError, setServerError] = useState<string | null>(null);
  const [isGoogleRedirecting, setIsGoogleRedirecting] = useState(false);

  const from = (location.state as { from?: unknown } | null)?.from;

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<LoginForm>({ resolver: zodResolver(loginSchema) });

  if (isAuthenticated && user) {
    return <Navigate to={resolvePostLoginRedirect(from, user.role)} replace />;
  }

  const onSubmit = async (values: LoginForm) => {
    setServerError(null);
    try {
      const loggedIn = await login(values.email, values.password);
      toast.success(`Welcome back, ${loggedIn.full_name}!`);
      navigate(resolvePostLoginRedirect(from, loggedIn.role), { replace: true });
    } catch (err) {
      setServerError(getErrorMessage(err, 'Unable to sign in.'));
    }
  };

  return (
    <main className="ambient-lavender grid min-h-dvh lg:grid-cols-12">
      {/* Form column */}
      <div className="flex flex-col justify-center px-4 py-8 sm:px-8 lg:col-span-6 lg:px-16 xl:px-24">
        <div className="mx-auto w-full max-w-[460px] bento-card p-7 sm:p-9 lg:p-10">
          <BrandLogo className="mb-7" />
          <h1 className="font-display text-2xl font-extrabold tracking-tight text-[#161224] sm:text-3xl">
            Welcome back
          </h1>
          <p className="mt-1.5 text-sm text-[#5B546D]">
            Sign in to book tickets, manage events, or run gate check-in.
          </p>

          {serverError && <ErrorBanner message={serverError} className="mt-5" />}

          <form onSubmit={handleSubmit(onSubmit)} className="mt-6 space-y-4" noValidate>
            <Input
              label="Email address"
              type="email"
              autoComplete="email"
              placeholder="you@example.com"
              error={errors.email?.message}
              {...register('email')}
            />
            <Input
              label="Password"
              type="password"
              autoComplete="current-password"
              placeholder="••••••••"
              error={errors.password?.message}
              {...register('password')}
            />
            <div className="flex justify-end -mt-2">
              <Link
                to="/forgot-password"
                className="text-xs font-semibold text-[#6D4AFF] hover:text-[#5B38F5]"
              >
                Forgot password?
              </Link>
            </div>
            <Button
              type="submit"
              fullWidth
              size="lg"
              loading={isSubmitting}
              disabled={isGoogleRedirecting}
              className="mt-2"
            >
              Sign in
            </Button>
          </form>

          <GoogleAuthSection
            intent="login"
            loading={isGoogleRedirecting}
            disabled={isSubmitting}
            onStart={() => {
              setServerError(null);
              setIsGoogleRedirecting(true);
            }}
          />

          <p className="mt-6 text-center text-sm text-[#5B546D]">
            New to Eventora?{' '}
            <Link to="/register" className="font-semibold text-[#6D4AFF] hover:text-[#5B38F5]">
              Create an account
            </Link>
          </p>
        </div>
      </div>

      {/* Calm Lavender Bento Value Panel (desktop) */}
      <div className="hidden lg:col-span-6 lg:flex lg:flex-col lg:justify-between border-l border-[#E6E2EE] bg-gradient-to-br from-[#F7F4FF] via-[#F1ECFF] to-[#ECE5FF] p-12 xl:p-16">
        <div className="inline-flex w-fit items-center gap-2 rounded-full border border-[#D7CAFF] bg-white/80 px-3 py-1 text-xs font-semibold text-[#5B38F5] backdrop-blur-xs">
          Eventora SaaS Platform
        </div>

        <div className="max-w-lg space-y-6">
          <h2 className="font-display text-4xl font-extrabold leading-[1.12] tracking-tight text-[#161224]">
            Modern ticketing, from seat hold to gate scan.
          </h2>
          <p className="text-sm leading-relaxed text-[#5B546D]">
            One unified platform for attendees, organizers, and administrators — backed by verified
            Razorpay payments and HMAC-signed PDF passes.
          </p>

          <div className="grid grid-cols-2 gap-3 pt-2">
            <div className="glass-panel rounded-2xl p-4">
              <CalendarCheck2 className="h-5 w-5 text-[#6D4AFF]" />
              <p className="mt-3 font-display text-sm font-bold text-[#161224]">Atomic Holds</p>
              <p className="mt-0.5 text-xs text-[#5B546D]">Zero overselling under load</p>
            </div>
            <div className="glass-panel rounded-2xl p-4">
              <QrCode className="h-5 w-5 text-[#6D4AFF]" />
              <p className="mt-3 font-display text-sm font-bold text-[#161224]">Signed QR Passes</p>
              <p className="mt-0.5 text-xs text-[#5B546D]">Instant gate verification</p>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2 text-xs font-medium text-[#5B546D]">
          <ShieldCheck className="h-4 w-4 text-[#0F8A5F]" />
          JWT rotation · Rate limiting · Strict RBAC
        </div>
      </div>
    </main>
  );
}
