import type { ReactNode } from 'react';
import { NavLink } from 'react-router-dom';
import { cn } from '@/lib/format';

export interface MobileTabItem {
  to?: string;
  label: string;
  icon: ReactNode;
  end?: boolean;
  onClick?: () => void;
}

/**
 * Native-app-like frosted bottom tab bar for mobile/tablet viewports.
 * Honors iOS safe-area insets and compacts automatically in landscape phones.
 */
export function MobileBottomNav({
  items,
  className,
  ariaLabel = 'Bottom navigation',
}: {
  items: MobileTabItem[];
  className?: string;
  ariaLabel?: string;
}) {
  return (
    <nav
      aria-label={ariaLabel}
      className={cn(
        'glass-chrome landscape-compact-nav pb-safe fixed inset-x-0 bottom-0 z-40 border-t border-[#E6E2EE]/90 pt-1.5 shadow-[0_-4px_24px_rgba(22,18,36,0.05)]',
        className,
      )}
    >
      <div
        className="mx-auto grid max-w-lg items-center px-1"
        style={{ gridTemplateColumns: `repeat(${items.length}, minmax(0, 1fr))` }}
      >
        {items.map((item) => {
          const inner = (isActive: boolean) => (
            <span className="flex flex-col items-center justify-center gap-0.5 py-1">
              <span
                className={cn(
                  'flex h-7 w-10 items-center justify-center rounded-full transition-all duration-150',
                  isActive ? 'bg-[#F1ECFF] text-[#6D4AFF]' : 'text-[#847C99]',
                )}
              >
                {item.icon}
              </span>
              <span
                className={cn(
                  'max-w-full truncate text-[10px] font-semibold leading-tight tracking-[0.01em]',
                  isActive ? 'text-[#5B38F5]' : 'text-[#847C99]',
                )}
              >
                {item.label}
              </span>
            </span>
          );

          if (!item.to) {
            return (
              <button
                key={item.label}
                type="button"
                onClick={item.onClick}
                className="min-w-0 rounded-xl transition-colors active:scale-95"
              >
                {inner(false)}
              </button>
            );
          }

          return (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className="min-w-0 rounded-xl transition-colors active:scale-95"
            >
              {({ isActive }) => inner(isActive)}
            </NavLink>
          );
        })}
      </div>
    </nav>
  );
}
