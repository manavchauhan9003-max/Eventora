import { useId } from 'react';
import { Link } from 'react-router-dom';
import { cn } from '@/lib/format';

export type BrandVariant = 'light' | 'dark' | 'mono';

const ORBIT_E_PATH =
  'M 34.39 6.5 A 35 35 0 1 0 26.01 23.42 L 14.49 13.05 A 19.5 19.5 0 0 1 -18.38 6.5 Z M -18.38 -6.5 A 19.5 19.5 0 0 1 18.38 -6.5 Z';
const BACK_ORBIT_PATH =
  'M -50 1 C -52 -11, -24 -17, 10 -15 C 32 -13.8, 49 -9, 52 -1 C 47 -6.8, 29 -10.8, 10 -12 C -22 -14, -47 -8, -48.5 1 Z';
const FRONT_ORBIT_PATH =
  'M -50 1 C -50.5 14, -22 15.5, 10 9.5 C 32 5.4, 49 -0.5, 53.5 -4 C 46 2.5, 29 9.5, 10 13.8 C -21 20.8, -51.5 21, -50 1 Z';
const GAP_CUT_PATH = 'M -50 1 C -50.5 17, -21 17.5, 10 11.6 C 31 7.6, 48 1.2, 53.5 -4';
const SPARKLE_PATH =
  'M 95 10 Q 97.6 22.4 110 25 Q 97.6 27.6 95 40 Q 92.4 27.6 80 25 Q 92.4 22.4 95 10 Z';

/**
 * Eventora Orbit Experience vector mark:
 * geometric lowercase "e" + diagonal orbital motion ring + upper-right four-point sparkle.
 */
export function EventoraIcon({
  size = 34,
  variant = 'light',
  className,
}: {
  size?: number;
  variant?: BrandVariant;
  className?: string;
}) {
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, '');
  const eGradId = `eo-e-${uid}`;
  const rGradId = `eo-r-${uid}`;
  const maskId = `eo-m-${uid}`;

  const isDark = variant === 'dark';
  const isMono = variant === 'mono';

  const eFill = isMono ? 'currentColor' : `url(#${eGradId})`;
  const backFill = isMono ? 'currentColor' : '#8B5CF6';
  const frontFill = isMono ? 'currentColor' : `url(#${rGradId})`;
  const sparkleFill = isMono ? 'currentColor' : isDark ? '#FFFFFF' : '#6A3DF4';

  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 120 120"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={cn('shrink-0', className)}
      aria-hidden="true"
    >
      <defs>
        {!isMono && (
          <>
            <linearGradient
              id={eGradId}
              x1={isDark ? 18 : 20}
              y1={isDark ? 22 : 24}
              x2={isDark ? 92 : 90}
              y2={isDark ? 104 : 102}
              gradientUnits="userSpaceOnUse"
            >
              <stop offset="0%" stopColor="#8B5CF6" />
              <stop offset="55%" stopColor={isDark ? '#C4B5FD' : '#6A3DF4'} />
              <stop offset="100%" stopColor={isDark ? '#C4B5FD' : '#6A3DF4'} />
            </linearGradient>
            <linearGradient
              id={rGradId}
              x1={2}
              y1={76}
              x2={108}
              y2={48}
              gradientUnits="userSpaceOnUse"
            >
              <stop offset="0%" stopColor={isDark ? '#8B5CF6' : '#6A3DF4'} />
              <stop offset="55%" stopColor={isDark ? '#C4B5FD' : '#8B5CF6'} />
              <stop offset="100%" stopColor={isDark ? '#FFFFFF' : '#C4B5FD'} />
            </linearGradient>
          </>
        )}
        <mask id={maskId}>
          <rect x="-10" y="-10" width="140" height="140" fill="white" />
          <g transform="translate(54, 67) rotate(-22)">
            <path
              d={GAP_CUT_PATH}
              stroke="black"
              strokeWidth={size <= 24 ? 10 : 8.5}
              strokeLinecap="round"
              fill="none"
            />
          </g>
        </mask>
      </defs>

      <g transform="translate(54, 67) rotate(-22)" opacity={isMono ? 0.65 : 0.85}>
        <path d={BACK_ORBIT_PATH} fill={backFill} />
      </g>

      <g mask={`url(#${maskId})`}>
        <g transform="translate(56, 65) rotate(-18)">
          <path d={ORBIT_E_PATH} fill={eFill} fillRule="evenodd" />
        </g>
      </g>

      <g transform="translate(54, 67) rotate(-22)">
        <path d={FRONT_ORBIT_PATH} fill={frontFill} />
      </g>

      <path d={SPARKLE_PATH} fill={sparkleFill} />
    </svg>
  );
}

/**
 * Primary horizontal Eventora lockup: Orbit Experience symbol + lowercase "eventora" wordmark.
 */
export function BrandLogo({
  className,
  collapsed = false,
  variant = 'light',
  size = 34,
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
            'font-display text-[22px] font-extrabold leading-none tracking-[-0.045em] lowercase',
            variant === 'dark' ? 'text-white' : 'text-[#1E0B3C]',
          )}
        >
          eventora
        </span>
      )}
    </Link>
  );
}
