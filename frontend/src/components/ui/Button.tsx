import type { ButtonHTMLAttributes } from 'react';
import { Loader2 } from 'lucide-react';
import { cn } from '@/lib/format';

type Variant = 'primary' | 'secondary' | 'outline' | 'ghost' | 'danger' | 'success' | 'soft';
type Size = 'sm' | 'md' | 'lg';

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
  loading?: boolean;
  fullWidth?: boolean;
}

const variantClasses: Record<Variant, string> = {
  primary:
    'bg-[#6D4AFF] text-white hover:bg-[#5B38F5] shadow-[0_1px_2px_rgba(109,74,255,0.28),inset_0_1px_0_rgba(255,255,255,0.18)] focus-visible:ring-[#6D4AFF] disabled:bg-[#C6B8FF] disabled:shadow-none',
  secondary:
    'bg-[#161224] text-white hover:bg-[#2A233E] shadow-xs focus-visible:ring-[#161224] disabled:bg-[#847C99]',
  soft:
    'bg-[#F1ECFF] text-[#5B38F5] hover:bg-[#E7DEFF] focus-visible:ring-[#6D4AFF] disabled:bg-[#F3F1F7] disabled:text-[#A49CB8]',
  outline:
    'border border-[#E6E2EE] bg-white text-[#161224] hover:bg-[#F7F5FB] hover:border-[#D3CDE0] shadow-[0_1px_2px_rgba(22,18,36,0.03)] focus-visible:ring-[#6D4AFF] disabled:text-[#A49CB8]',
  ghost:
    'text-[#5B546D] hover:bg-[#F3F1F7] hover:text-[#161224] focus-visible:ring-[#9375FF] disabled:text-[#A49CB8]',
  danger:
    'bg-[#C93654] text-white hover:bg-[#B02845] shadow-xs focus-visible:ring-[#C93654] disabled:bg-[#EBA6B5]',
  success:
    'bg-[#0F8A5F] text-white hover:bg-[#0B734E] shadow-xs focus-visible:ring-[#0F8A5F] disabled:bg-[#8FD1B8]',
};

const sizeClasses: Record<Size, string> = {
  sm: 'h-8.5 px-3 text-xs gap-1.5 rounded-[10px]',
  md: 'h-10 px-4 text-sm gap-2 rounded-xl',
  lg: 'h-11 px-5 text-sm gap-2 rounded-xl',
};

export function Button({
  variant = 'primary',
  size = 'md',
  loading = false,
  fullWidth = false,
  className,
  disabled,
  children,
  type = 'button',
  ...props
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || loading}
      className={cn(
        'inline-flex items-center justify-center font-medium whitespace-nowrap transition-all duration-150 ease-out active:scale-[0.985] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-offset-[#FAF9FC] disabled:cursor-not-allowed disabled:active:scale-100',
        variantClasses[variant],
        sizeClasses[size],
        fullWidth && 'w-full',
        className,
      )}
      {...props}
    >
      {loading && <Loader2 className="h-4 w-4 animate-spin shrink-0" />}
      {children}
    </button>
  );
}
