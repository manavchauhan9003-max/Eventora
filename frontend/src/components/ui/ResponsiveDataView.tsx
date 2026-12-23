import type { ReactNode } from 'react';
import { cn } from '@/lib/format';

export interface DataColumn<T> {
  key: string;
  header: string;
  align?: 'left' | 'right' | 'center';
  className?: string;
  render: (row: T) => ReactNode;
}

/**
 * Adaptive data view:
 * - Desktop / Tablet (≥ 768px): Clean minimalist SaaS table
 * - Mobile (< 768px): Native-feeling stacked cards with zero horizontal scrolling
 */
export function ResponsiveDataView<T>({
  data,
  keyExtractor,
  columns,
  renderMobileCard,
  empty,
  className,
}: {
  data: T[];
  keyExtractor: (row: T) => string | number;
  columns: DataColumn<T>[];
  renderMobileCard: (row: T) => ReactNode;
  empty?: ReactNode;
  className?: string;
}) {
  if (data.length === 0) {
    return <>{empty ?? null}</>;
  }

  const alignClass = (align?: 'left' | 'right' | 'center') =>
    align === 'right' ? 'text-right' : align === 'center' ? 'text-center' : 'text-left';

  return (
    <div className={className}>
      {/* Desktop & tablet table */}
      <div className="hidden overflow-x-auto md:block">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-[#E6E2EE] text-[11px] font-semibold uppercase tracking-wider text-[#847C99]">
              {columns.map((col) => (
                <th key={col.key} className={cn('pb-3 px-3 first:pl-0 last:pr-0', alignClass(col.align), col.className)}>
                  {col.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-[#F1EEF6]">
            {data.map((row) => (
              <tr key={keyExtractor(row)} className="transition-colors hover:bg-[#FAF9FC]">
                {columns.map((col) => (
                  <td key={col.key} className={cn('py-3.5 px-3 first:pl-0 last:pr-0', alignClass(col.align), col.className)}>
                    {col.render(row)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Mobile card list */}
      <div className="space-y-3 md:hidden">
        {data.map((row) => (
          <div
            key={keyExtractor(row)}
            className="rounded-xl border border-[#E6E2EE] bg-white p-4 shadow-[0_1px_2px_rgba(22,18,36,0.03)]"
          >
            {renderMobileCard(row)}
          </div>
        ))}
      </div>
    </div>
  );
}
