import type { HTMLAttributes } from 'react';
import { cn } from '@/lib/format';

/**
 * 12-column responsive Bento Grid:
 * - Mobile (< 640px): single column stack
 * - Tablet (640px–1023px): 2 columns
 * - Laptop / Desktop (≥ 1024px): 12 columns
 */
export function BentoGrid({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        'grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-12 lg:gap-5',
        className,
      )}
      {...props}
    />
  );
}

type SpanOption = 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 12;

const lgSpanClasses: Record<SpanOption, string> = {
  2: 'lg:col-span-2',
  3: 'lg:col-span-3',
  4: 'lg:col-span-4',
  5: 'lg:col-span-5',
  6: 'lg:col-span-6',
  7: 'lg:col-span-7',
  8: 'lg:col-span-8',
  9: 'lg:col-span-9',
  12: 'lg:col-span-12',
};

export function BentoTile({
  span = 4,
  tabletFull = false,
  interactive = false,
  className,
  ...props
}: HTMLAttributes<HTMLDivElement> & {
  span?: SpanOption;
  tabletFull?: boolean;
  interactive?: boolean;
}) {
  return (
    <div
      className={cn(
        interactive ? 'bento-card-interactive' : 'bento-card',
        'min-w-0',
        tabletFull && 'sm:col-span-2',
        lgSpanClasses[span],
        className,
      )}
      {...props}
    />
  );
}
