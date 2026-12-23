import { Link } from 'react-router-dom';
import { cn } from '@/lib/format';

export type BrandVariant = 'light' | 'dark';

/**
 * Pure flat geometric folded-ticket "E" vector mark.
 * Uses only solid brand palette fills (#7654DC, #5428B8, #EDE5FF, #FFFFFF) with transparent background.
 */
export function EventoraIcon({
  size = 32,
  variant = 'light',
  className,
}: {
  size?: number;
  variant?: BrandVariant;
  className?: string;
}) {
  const spineColor = variant === 'dark' ? '#EDE5FF' : '#5428B8';
  const stubColor = variant === 'dark' ? '#FFFFFF' : '#EDE5FF';

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 100 100"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={cn('shrink-0', className)}
      aria-hidden="true"
    >
      <path d="M12 24 C12 16 17 11 25 9 L36 6 L36 92 L24 94 C16 95 12 89 12 81 Z" fill={spineColor} />
      <path
        d="M24 9 L78 5 C84 5 88 9 88 15 L88 22 C88 26 85 29 80 30 L34 36 C28 37 24 33 24 27 Z"
        fill="#7654DC"
      />
      <path
        d="M24 72 L80 65 C85 64 88 67 88 72 L88 80 C88 85 84 89 79 90 L24 94 C18 94 14 89 14 83 C14 77 18 73 24 72 Z"
        fill="#7654DC"
      />
      <path
        d="M31 44 L73 39 C76 38.6 78.5 40.8 78.5 43.8 A4.2 4.2 0 0 0 78.5 52.2 C78.5 55.2 76 57.6 73 58 L31 63 Z"
        fill={stubColor}
      />
      <path d="M24 36 L34 35 L34 71 L24 72 Z" fill={spineColor} />
      {variant === 'light' && (
        <rect x="33.5" y="34" width="2.2" height="38" rx="1.1" fill="#FFFFFF" fillOpacity="0.35" />
      )}
    </svg>
  );
}

/**
 * Horizontal Eventora brand lockup: custom geometric E + lowercase "eventora" wordmark.
 */
export function BrandLogo({
  className,
  collapsed = false,
  variant = 'light',
  size = 30,
}: {
  className?: string;
  collapsed?: boolean;
  variant?: BrandVariant;
  size?: number;
}) {
  return (
    <Link
      to="/events"
      className={cn('group inline-flex shrink-0 items-center gap-2', className)}
      aria-label="eventora home"
    >
      <EventoraIcon
        size={size}
        variant={variant}
        className="transition-transform duration-200 group-hover:scale-105"
      />
      {!collapsed && (
        <span
          className={cn(
            'font-display text-[21px] font-extrabold leading-none tracking-[-0.04em] lowercase',
            variant === 'dark' ? 'text-white' : 'text-[#160D2B]',
          )}
        >
          eventora
        </span>
      )}
    </Link>
  );
}
