import type { ReactNode } from 'react';
import { CalendarDays } from 'lucide-react';
import { Input, Select } from '@/components/ui/FormControls';
import { COMMON_TIMEZONES } from '@/lib/format';
import { cn } from '@/lib/format';

export interface AnalyticsFilterState {
  date_from: string;
  date_to: string;
  timezone: string;
  group_by: 'day' | 'month';
}

export function AnalyticsFilterBar({
  value,
  onChange,
  showGroupBy = true,
  extra,
}: {
  value: AnalyticsFilterState;
  onChange: (next: AnalyticsFilterState) => void;
  showGroupBy?: boolean;
  extra?: ReactNode;
}) {
  const presets = [
    { label: '7D', days: 7 },
    { label: '30D', days: 30 },
    { label: '90D', days: 90 },
    { label: '12M', days: 365 },
  ];

  const setPresetDays = (days: number) => {
    const end = new Date();
    const start = new Date();
    start.setDate(end.getDate() - (days - 1));
    const fmt = (d: Date) => d.toISOString().slice(0, 10);
    onChange({
      ...value,
      date_from: fmt(start),
      date_to: fmt(end),
      group_by: days > 90 ? 'month' : 'day',
    });
  };

  return (
    <div className="bento-card mb-6 p-4 sm:p-5">
      <div className="mb-3.5 flex flex-wrap items-center justify-between gap-2.5 border-b border-[#F1EEF6] pb-3.5">
        <div className="flex items-center gap-2 text-xs font-semibold text-[#5B546D]">
          <CalendarDays className="h-4 w-4 text-[#6D4AFF]" />
          <span>Date &amp; Grouping</span>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {presets.map((p) => (
            <button
              key={p.label}
              type="button"
              onClick={() => setPresetDays(p.days)}
              className={cn(
                'shrink-0 rounded-full border border-[#E6E2EE] bg-[#FAF9FC] px-3 py-1 text-[11px] font-semibold text-[#5B546D] transition-colors hover:border-[#D7CAFF] hover:bg-[#F1ECFF] hover:text-[#5B38F5]',
              )}
            >
              Last {p.label}
            </button>
          ))}
          <button
            type="button"
            onClick={() => onChange({ ...value, date_from: '', date_to: '' })}
            className="shrink-0 rounded-full px-2.5 py-1 text-[11px] font-semibold text-[#847C99] transition-colors hover:bg-[#F3F1F7] hover:text-[#161224]"
          >
            Reset
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <Input
          type="date"
          label="From date"
          value={value.date_from}
          onChange={(e) => onChange({ ...value, date_from: e.target.value })}
        />
        <Input
          type="date"
          label="To date"
          value={value.date_to}
          onChange={(e) => onChange({ ...value, date_to: e.target.value })}
        />
        <Select
          label="Timezone"
          value={value.timezone}
          onChange={(e) => onChange({ ...value, timezone: e.target.value })}
        >
          {COMMON_TIMEZONES.map((tz) => (
            <option key={tz} value={tz}>
              {tz}
            </option>
          ))}
        </Select>
        {showGroupBy && (
          <Select
            label="Group by"
            value={value.group_by}
            onChange={(e) => onChange({ ...value, group_by: e.target.value as 'day' | 'month' })}
          >
            <option value="day">Day</option>
            <option value="month">Month</option>
          </Select>
        )}
        {extra}
      </div>
    </div>
  );
}
