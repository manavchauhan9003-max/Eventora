import type { HTMLAttributes, ReactNode } from 'react';
import { cn } from '@/lib/format';

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('bento-card min-w-0', className)} {...props} />;
}

export function CardHeader({
  title,
  description,
  action,
  className,
}: {
  title: string;
  description?: string;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        'flex flex-wrap items-start justify-between gap-3 border-b border-[#F1EEF6] px-5 py-4 sm:px-6',
        className,
      )}
    >
      <div className="min-w-0">
        <h3 className="font-display text-[15px] font-semibold tracking-tight text-[#161224]">
          {title}
        </h3>
        {description && <p className="mt-0.5 text-xs sm:text-sm text-[#5B546D]">{description}</p>}
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}

export function CardContent({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('p-5 sm:p-6', className)} {...props} />;
}

export function StatCard({
  label,
  value,
  sublabel,
  icon,
  tone = 'slate',
  featured = false,
}: {
  label: string;
  value: string | number;
  sublabel?: string;
  icon?: ReactNode;
  tone?: 'slate' | 'indigo' | 'emerald' | 'amber' | 'rose';
  featured?: boolean;
}) {
  const iconTone: Record<string, string> = {
    slate: 'bg-[#F3F1F7] text-[#5B546D]',
    indigo: 'bg-[#F1ECFF] text-[#6D4AFF]',
    emerald: 'bg-[#ECFDF5] text-[#0F8A5F]',
    amber: 'bg-[#FFFBEB] text-[#B46A08]',
    rose: 'bg-[#FFF1F3] text-[#C93654]',
  };

  return (
    <Card
      className={cn(
        'p-5 transition-all duration-200 hover:border-[#D7CAFF]',
        featured && 'border-[#D7CAFF] bg-gradient-to-br from-white via-white to-[#F6F3FF]',
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-[#847C99]">
            {label}
          </p>
          <p className="mt-2 font-display text-2xl font-bold tracking-tight text-[#161224] tabular-nums sm:text-[26px]">
            {value}
          </p>
          {sublabel && <p className="mt-1.5 text-xs text-[#5B546D]">{sublabel}</p>}
        </div>
        {icon && (
          <div
            className={cn(
              'flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ring-1 ring-inset ring-black/[0.03]',
              iconTone[tone],
            )}
          >
            {icon}
          </div>
        )}
      </div>
    </Card>
  );
}
