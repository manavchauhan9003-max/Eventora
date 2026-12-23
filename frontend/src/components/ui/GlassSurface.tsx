import type { HTMLAttributes } from 'react';
import { cn } from '@/lib/format';

export function GlassSurface({
  variant = 'panel',
  className,
  ...props
}: HTMLAttributes<HTMLDivElement> & {
  variant?: 'chrome' | 'panel';
}) {
  return (
    <div
      className={cn(
        variant === 'chrome' ? 'glass-chrome border-[#E6E2EE]/80' : 'glass-panel rounded-2xl',
        className,
      )}
      {...props}
    />
  );
}
