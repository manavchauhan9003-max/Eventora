import { useEffect, type ReactNode } from 'react';
import { X } from 'lucide-react';
import { cn } from '@/lib/format';

/**
 * Adaptive Modal:
 * - Mobile (< 640px): Native-app-like bottom sheet with grabber pill & safe-area footer
 * - Tablet / Desktop (≥ 640px): Crisp centered dialog
 */
export function Modal({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  size = 'md',
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: string;
  children: ReactNode;
  footer?: ReactNode;
  size?: 'sm' | 'md' | 'lg' | 'xl';
}) {
  useEffect(() => {
    if (!open) return;
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.body.style.overflow = 'hidden';
    window.addEventListener('keydown', handleKey);
    return () => {
      document.body.style.overflow = '';
      window.removeEventListener('keydown', handleKey);
    };
  }, [open, onClose]);

  if (!open) return null;

  const sizeClass = {
    sm: 'sm:max-w-sm',
    md: 'sm:max-w-lg',
    lg: 'sm:max-w-2xl',
    xl: 'sm:max-w-4xl',
  }[size];

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center sm:items-center sm:p-4"
      role="dialog"
      aria-modal="true"
      aria-label={title}
    >
      <div
        className="animate-fade-in absolute inset-0 bg-[#161224]/40 backdrop-blur-[3px]"
        onClick={onClose}
      />
      <div
        className={cn(
          'animate-sheet-up sm:animate-dialog-in relative z-10 flex max-h-[92dvh] w-full max-w-full flex-col overflow-hidden rounded-t-[24px] border border-[#E6E2EE] bg-white shadow-[0_24px_64px_rgba(22,18,36,0.18)] sm:max-h-[88dvh] sm:rounded-2xl',
          sizeClass,
        )}
      >
        {/* Mobile grabber indicator */}
        <div className="flex justify-center pt-2.5 sm:hidden" aria-hidden="true">
          <span className="h-1 w-10 rounded-full bg-[#D3CDE0]" />
        </div>

        <div className="flex items-start justify-between gap-4 border-b border-[#F1EEF6] px-5 pb-4 pt-3 sm:px-6 sm:py-4">
          <div className="min-w-0">
            <h2 className="font-display text-lg font-bold tracking-tight text-[#161224]">
              {title}
            </h2>
            {description && <p className="mt-0.5 text-sm text-[#5B546D]">{description}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            className="rounded-xl p-1.5 text-[#847C99] transition-colors hover:bg-[#F3F1F7] hover:text-[#161224]"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <div className="subtle-scroll flex-1 overflow-y-auto px-5 py-4 sm:px-6">{children}</div>

        {footer && (
          <div className="pb-safe flex flex-wrap items-center justify-end gap-2 border-t border-[#F1EEF6] bg-[#FAF9FC] px-5 py-3 sm:rounded-b-2xl sm:px-6 sm:py-3.5">
            {footer}
          </div>
        )}
      </div>
    </div>
  );
}
