import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { CalendarDays, CalendarPlus, MapPin, QrCode, Settings } from 'lucide-react';
import { listMyEvents } from '@/api/events';
import { EventBannerFallback } from '@/components/shared/EventCard';
import { StatusBadge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { EmptyState, ErrorBanner, PageHeader, Pagination, Skeleton } from '@/components/ui/Feedback';
import { cn, formatEventDate, formatEventTime } from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';
import type { EventStatus } from '@/types/api';
import { resolveBannerUrl } from '@/api/events';

const STATUS_TABS: Array<{ label: string; value: EventStatus | 'all' }> = [
  { label: 'All', value: 'all' },
  { label: 'Draft', value: 'draft' },
  { label: 'Pending Review', value: 'pending_approval' },
  { label: 'Published', value: 'published' },
  { label: 'Rejected', value: 'rejected' },
  { label: 'Cancelled', value: 'cancelled' },
  { label: 'Completed', value: 'completed' },
];

function EventThumb({ title, category, bannerUrl }: { title: string; category: string; bannerUrl: string | null }) {
  const [failed, setFailed] = useState(false);
  return (
    <div className="relative h-20 w-32 shrink-0 overflow-hidden rounded-xl border border-[#E6E2EE] bg-[#F3F1F7] hidden sm:block">
      {bannerUrl && !failed ? (
        <img
          src={resolveBannerUrl(bannerUrl)}
          alt=""
          className="h-full w-full object-cover"
          onError={() => setFailed(true)}
        />
      ) : (
        <EventBannerFallback title={title} category={category} />
      )}
    </div>
  );
}

export function OrganizerEventsPage() {
  const [statusTab, setStatusTab] = useState<EventStatus | 'all'>('all');
  const [page, setPage] = useState(1);

  const query = useQuery({
    queryKey: ['my-events', statusTab, page],
    queryFn: () =>
      listMyEvents({
        page,
        page_size: 12,
        status: statusTab === 'all' ? undefined : statusTab,
      }),
    placeholderData: (prev) => prev,
  });

  return (
    <div>
      <PageHeader
        title="My Events"
        description="Draft new shows, submit for review, manage ticket tiers, and track gate check-ins."
        actions={
          <Link to="/organizer/events/new">
            <Button>
              <CalendarPlus className="h-4 w-4" />
              Create Event
            </Button>
          </Link>
        }
      />

      {/* Status filter pills */}
      <div className="no-scrollbar mb-6 flex items-center gap-2 overflow-x-auto pb-1">
        {STATUS_TABS.map((tab) => (
          <button
            key={tab.value}
            type="button"
            onClick={() => {
              setStatusTab(tab.value);
              setPage(1);
            }}
            className={cn(
              'shrink-0 rounded-full px-3.5 py-1.5 text-xs font-semibold transition-all duration-150',
              statusTab === tab.value
                ? 'bg-[#6D4AFF] text-white shadow-xs'
                : 'border border-[#E6E2EE] bg-white text-[#5B546D] hover:border-[#D7CAFF] hover:text-[#161224]',
            )}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {query.isError && (
        <ErrorBanner
          message={getErrorMessage(query.error)}
          onRetry={() => query.refetch()}
          className="mb-5"
        />
      )}

      {query.isLoading ? (
        <div className="space-y-3">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-24 rounded-2xl" />
          ))}
        </div>
      ) : query.data && query.data.items.length === 0 ? (
        <EmptyState
          icon={<CalendarDays className="h-6 w-6" />}
          title="No events found"
          description={
            statusTab === 'all'
              ? 'Create your first event draft to get started.'
              : 'No events currently match this status filter.'
          }
          action={
            <Link to="/organizer/events/new">
              <Button>
                <CalendarPlus className="h-4 w-4" />
                Create Event
              </Button>
            </Link>
          }
        />
      ) : (
        <div className="space-y-3.5">
          {query.data?.items.map((event) => (
            <div key={event.id} className="bento-card-interactive p-4 sm:p-5">
              <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex min-w-0 flex-1 items-center gap-4">
                  <EventThumb
                    key={event.banner_image_url || 'none'}
                    title={event.title}
                    category={event.category.name}
                    bannerUrl={event.banner_image_url}
                  />
                  <div className="min-w-0 flex-1 space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusBadge status={event.status} />
                    <span className="rounded-full bg-[#F1ECFF] px-2.5 py-0.5 text-[11px] font-semibold text-[#5B38F5]">
                      {event.category.name}
                    </span>
                  </div>
                  <Link
                    to={`/organizer/events/${event.id}`}
                    className="block truncate font-display text-base font-bold text-[#161224] transition-colors hover:text-[#6D4AFF] sm:text-lg"
                  >
                    {event.title}
                  </Link>
                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-[#5B546D]">
                    <span className="inline-flex items-center gap-1.5">
                      <CalendarDays className="h-3.5 w-3.5 text-[#6D4AFF]" />
                      {formatEventDate(event.start_datetime, event.timezone)} ·{' '}
                      {formatEventTime(event.start_datetime, event.timezone)}
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <MapPin className="h-3.5 w-3.5 text-[#847C99]" />
                      {event.venue_name}, {event.city}
                    </span>
                  </div>
                  {event.status === 'rejected' && event.rejection_reason && (
                    <p className="rounded-xl border border-[#F9C6D0] bg-[#FFF1F3] px-3 py-2 text-xs text-[#991F38]">
                      <strong>Feedback:</strong> {event.rejection_reason}
                    </p>
                  )}
                  </div>
                </div>

                <div className="flex shrink-0 flex-wrap items-center gap-2 border-t border-[#F1EEF6] pt-3 sm:border-0 sm:pt-0">
                  {event.status === 'published' && (
                    <Link to={`/check-in?event_id=${event.id}`}>
                      <Button variant="soft" size="sm">
                        <QrCode className="h-3.5 w-3.5" />
                        Scan
                      </Button>
                    </Link>
                  )}
                  <Link to={`/organizer/events/${event.id}`}>
                    <Button variant="outline" size="sm">
                      <Settings className="h-3.5 w-3.5" />
                      Manage
                    </Button>
                  </Link>
                </div>
              </div>
            </div>
          ))}

          {query.data && (
            <Pagination
              page={query.data.page}
              pageSize={query.data.page_size}
              total={query.data.total}
              onPageChange={setPage}
            />
          )}
        </div>
      )}
    </div>
  );
}
