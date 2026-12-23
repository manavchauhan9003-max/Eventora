import { useState } from 'react';
import { Link, Navigate, useNavigate } from 'react-router-dom';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { toast } from 'sonner';
import { Check, Lock, ShieldCheck, Ticket } from 'lucide-react';
import { useAuth } from '@/features/auth/AuthContext';
import { GoogleAuthSection } from './GoogleAuthSection';
import { Input } from '@/components/ui/FormControls';
import { Button } from '@/components/ui/Button';
import { ErrorBanner } from '@/components/ui/Feedback';
import { BrandLogo } from '@/components/layout/PublicLayout';
import { getErrorMessage } from '@/lib/errors';
import { cn, getHomePathForRole } from '@/lib/format';

const registerSchema = z.object({
  full_name: z.string().trim().min(1, 'Full name is required').max(100, 'Max 100 characters'),
  email: z.string().trim().email('Enter a valid email address'),
  password: z
    .string()
    .min(8, 'Must be at least 8 characters')
    .max(128, 'Max 128 characters')
    .refine((v) => /[A-Za-z]/.test(v), 'Must include at least one letter')
    .refine((v) => /\d/.test(v), 'Must include at least one digit'),
});

type RegisterForm = z.infer<typeof registerSchema>;

export function RegisterPage() {
  const { register: registerAccount, login, isAuthenticated, user } = useAuth();
  const navigate = useNavigate();
  const [serverError, setServerError] = useState<string | null>(null);
  const [isGoogleRedirecting, setIsGoogleRedirecting] = useState(false);

  const {
    register,
    handleSubmit,
    watch,
    formState: { errors, isSubmitting },
  } = useForm<RegisterForm>({
    resolver: zodResolver(registerSchema),
    defaultValues: { full_name: '', email: '', password: '' },
  });

  if (isAuthenticated && user) {
    return <Navigate to={getHomePathForRole(user.role)} replace />;
  }

  const passwordVal = watch('password') || '';
  const checks = [
    { label: 'At least 8 characters', ok: passwordVal.length >= 8 },
    { label: 'Contains a letter (A–Z)', ok: /[A-Za-z]/.test(passwordVal) },
    { label: 'Contains a number (0–9)', ok: /\d/.test(passwordVal) },
  ];

  const onSubmit = async (values: RegisterForm) => {
    setServerError(null);
    try {
      await registerAccount(values);
      await login(values.email, values.password);
      toast.success('Account created! Welcome to Eventora.');
      navigate('/events', { replace: true });
    } catch (err) {
      setServerError(getErrorMessage(err, 'Could not create account.'));
    }
  };

  return (
    <main className="ambient-lavender grid min-h-dvh lg:grid-cols-12">
      <div className="flex flex-col justify-center px-4 py-8 sm:px-8 lg:col-span-6 lg:px-16 xl:px-24">
        <div className="mx-auto w-full max-w-[460px] bento-card p-7 sm:p-9 lg:p-10">
          <BrandLogo className="mb-7" />
          <h1 className="font-display text-2xl font-extrabold tracking-tight text-[#161224] sm:text-3xl">
            Create your account
          </h1>
          <p className="mt-1.5 text-sm text-[#5B546D]">
            Sign up with email or Google — new accounts start as{' '}
            <span className="font-semibold text-[#161224]">Customer</span>. Admins can promote
            organizers anytime.
          </p>

          {serverError && <ErrorBanner message={serverError} className="mt-5" />}

          <form onSubmit={handleSubmit(onSubmit)} className="mt-6 space-y-4" noValidate>
            <Input
              label="Full name"
              autoComplete="name"
              placeholder="Aarav Sharma"
              error={errors.full_name?.message}
              {...register('full_name')}
            />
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
              autoComplete="new-password"
              placeholder="Create a strong password"
              error={errors.password?.message}
              {...register('password')}
            />

            <ul className="space-y-1.5 rounded-xl border border-[#E6E2EE] bg-white p-3.5 text-xs">
              {checks.map((c) => (
                <li
                  key={c.label}
                  className={cn(
                    'flex items-center gap-2 transition-colors',
                    c.ok ? 'font-medium text-[#0F8A5F]' : 'text-[#847C99]',
                  )}
                >
                  <span
                    className={cn(
                      'flex h-4 w-4 shrink-0 items-center justify-center rounded-full transition-colors',
                      c.ok ? 'bg-[#ECFDF5] text-[#0F8A5F]' : 'bg-[#F3F1F7] text-[#B0A7C4]',
                    )}
                  >
                    <Check className="h-2.5 w-2.5" />
                  </span>
                  <span>{c.label}</span>
                </li>
              ))}
            </ul>

            <Button
              type="submit"
              fullWidth
              size="lg"
              loading={isSubmitting}
              disabled={isGoogleRedirecting}
              className="mt-2"
            >
              Create account
            </Button>
          </form>

          <GoogleAuthSection
            intent="register"
            loading={isGoogleRedirecting}
            disabled={isSubmitting}
            onStart={() => {
              setServerError(null);
              setIsGoogleRedirecting(true);
            }}
          />

          <p className="mt-6 text-center text-sm text-[#5B546D]">
            Already have an account?{' '}
            <Link to="/login" className="font-semibold text-[#6D4AFF] hover:text-[#5B38F5]">
              Sign in
            </Link>
          </p>
        </div>
      </div>

      <div className="hidden lg:col-span-6 lg:flex lg:flex-col lg:justify-between border-l border-[#E6E2EE] bg-gradient-to-br from-[#F7F4FF] via-[#F1ECFF] to-[#ECE5FF] p-12 xl:p-16">
        <div className="inline-flex w-fit items-center gap-2 rounded-full border border-[#D7CAFF] bg-white/80 px-3 py-1 text-xs font-semibold text-[#5B38F5] backdrop-blur-xs">
          Customer Registration
        </div>

        <div className="max-w-lg space-y-6">
          <h2 className="font-display text-4xl font-extrabold leading-[1.12] tracking-tight text-[#161224]">
            Instant bookings. Secure QR passes in seconds.
          </h2>
          <p className="text-sm leading-relaxed text-[#5B546D]">
            Reserve seats before they sell out, pay securely with Razorpay, and access printable
            PDF tickets with unique signed QR codes for every guest.
          </p>

          <div className="grid grid-cols-2 gap-3 pt-2">
            <div className="glass-panel rounded-2xl p-4">
              <Ticket className="h-5 w-5 text-[#6D4AFF]" />
              <p className="mt-3 font-display text-sm font-bold text-[#161224]">PDF QR Wallet</p>
              <p className="mt-0.5 text-xs text-[#5B546D]">Tokens never exposed in JSON</p>
            </div>
            <div className="glass-panel rounded-2xl p-4">
              <Lock className="h-5 w-5 text-[#6D4AFF]" />
              <p className="mt-3 font-display text-sm font-bold text-[#161224]">Argon2id Auth</p>
              <p className="mt-0.5 text-xs text-[#5B546D]">Industry-grade password hashing</p>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2 text-xs font-medium text-[#5B546D]">
          <ShieldCheck className="h-4 w-4 text-[#0F8A5F]" />
          Emails normalized &amp; validated server-side
        </div>
      </div>
    </main>
  );
}
