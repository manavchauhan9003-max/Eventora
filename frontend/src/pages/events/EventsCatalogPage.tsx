import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  CalendarSearch,
  MapPin,
  RotateCcw,
  Search,
  ShieldCheck,
  SlidersHorizontal,
  Ticket,
  Zap,
} from 'lucide-react';
import { listCategories, listPublicEvents } from '@/api/events';
import { EventCard } from '@/components/shared/EventCard';
import { Input, Select } from '@/components/ui/FormControls';
import { Button } from '@/components/ui/Button';
import { Modal } from '@/components/ui/Modal';
import { EmptyState, ErrorBanner, Pagination, Skeleton } from '@/components/ui/Feedback';
import { getErrorMessage } from '@/lib/errors';
import { cn } from '@/lib/format';

export function EventsCatalogPage() {
  const [searchInput, setSearchInput] = useState('');
  const [debouncedQ, setDebouncedQ] = useState('');
  const [categoryId, setCategoryId] = useState('');
  const [city, setCity] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [sortBy, setSortBy] = useState<'start_datetime' | 'created_at'>('start_datetime');
  const [order, setOrder] = useState<'asc' | 'desc'>('asc');
  const [page, setPage] = useState(1);
  const [filtersOpen, setFiltersOpen] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedQ(searchInput.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(timer);
  }, [searchInput]);

  const { data: categories = [] } = useQuery({
    queryKey: ['categories'],
    queryFn: listCategories,
    staleTime: 5 * 60_000,
  });

  // Backend GET /api/v1/events requires timezone-aware ISO datetimes for date_from/date_to.
  const dateFromIso = dateFrom ? new Date(`${dateFrom}T00:00:00`).toISOString() : undefined;
  const dateToIso = dateTo ? new Date(`${dateTo}T23:59:59`).toISOString() : undefined;

  const eventsQuery = useQuery({
    queryKey: [
      'public-events',
      { q: debouncedQ, categoryId, city: city.trim(), dateFromIso, dateToIso, sortBy, order, page },
    ],
    queryFn: () =>
      listPublicEvents({
        q: debouncedQ || undefined,
        category_id: categoryId ? Number(categoryId) : undefined,
        city: city.trim() || undefined,
        date_from: dateFromIso,
        date_to: dateToIso,
        sort_by: sortBy,
        order,
        page,
        page_size: 12,
      }),
    placeholderData: (prev) => prev,
  });

  const activeAdvancedCount = [dateFrom, dateTo, sortBy !== 'start_datetime', order !== 'asc'].filter(
    Boolean,
  ).length;
  const hasActiveFilters = Boolean(debouncedQ || categoryId || city || dateFrom || dateTo);

  const resetFilters = () => {
    setSearchInput('');
    setDebouncedQ('');
    setCategoryId('');
    setCity('');
    setDateFrom('');
    setDateTo('');
    setSortBy('start_datetime');
    setOrder('asc');
    setPage(1);
  };

  const events = eventsQuery.data?.items ?? [];
  const showFeaturedFirst = page === 1 && !hasActiveFilters && events.length >= 2;

  const filterFields = (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
      <Input
        type="date"
        label="Starts on or after"
        value={dateFrom}
        onChange={(e) => {
          setDateFrom(e.target.value);
          setPage(1);
        }}
      />
      <Input
        type="date"
        label="Starts on or before"
        value={dateTo}
        onChange={(e) => {
          setDateTo(e.target.value);
          setPage(1);
        }}
      />
      <Select
        label="Sort by"
        value={sortBy}
        onChange={(e) => {
          setSortBy(e.target.value as 'start_datetime' | 'created_at');
          setPage(1);
        }}
      >
        <option value="start_datetime">Event date</option>
        <option value="created_at">Recently added</option>
      </Select>
      <Select
        label="Order"
        value={order}
        onChange={(e) => {
          setOrder(e.target.value as 'asc' | 'desc');
          setPage(1);
        }}
      >
        <option value="asc">Ascending</option>
        <option value="desc">Descending</option>
      </Select>
    </div>
  );

  return (
    <div className="ambient-lavender">
      {/* Minimalist Light Editorial SaaS Hero */}
      <section className="mx-auto max-w-7xl px-4 pb-6 pt-8 sm:px-6 sm:pb-8 sm:pt-12 lg:px-8 lg:pt-14">
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12 lg:items-end">
          <div className="lg:col-span-8 min-w-0">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-[#D7CAFF] bg-[#F1ECFF] px-3 py-1 text-[11px] font-semibold text-[#5B38F5]">
              <Zap className="h-3 w-3" />
              Verified events · Instant QR passes
            </span>
            <h1 className="mt-4 font-display text-3xl font-extrabold tracking-tight text-[#161224] sm:text-5xl sm:leading-[1.08]">
              Curated live events,{' '}
              <span className="text-[#6D4AFF]">booked in seconds.</span>
            </h1>
            <p className="mt-3 max-w-2xl text-sm leading-relaxed text-[#5B546D] sm:text-base">
              Discover upcoming concerts, festivals, and workshops with live seat inventory, secure
              Razorpay checkout, and cryptographically signed digital tickets.
            </p>
          </div>

          {/* Subtle Bento trust micro-tiles (desktop/tablet) */}
          <div className="hidden gap-3 sm:grid sm:grid-cols-2 lg:col-span-4">
            <div className="bento-card p-3.5">
              <div className="flex items-center gap-2 text-xs font-semibold text-[#161224]">
                <ShieldCheck className="h-4 w-4 text-[#0F8A5F]" />
                Server-verified
              </div>
              <p className="mt-1 text-[11px] text-[#847C99]">Atomic holds &amp; HMAC QR passes</p>
            </div>
            <div className="bento-card p-3.5">
              <div className="flex items-center gap-2 text-xs font-semibold text-[#161224]">
                <Ticket className="h-4 w-4 text-[#6D4AFF]" />
                {eventsQuery.data ? `${eventsQuery.data.total} Live` : 'Live Catalog'}
              </div>
              <p className="mt-1 text-[11px] text-[#847C99]">Direct organizer listings</p>
            </div>
          </div>
        </div>

        {/* Floating Subtle Glass Search Pill */}
        <div className="glass-panel mt-7 flex flex-col gap-2.5 p-2.5 sm:flex-row sm:items-center sm:gap-2">
          <div className="relative flex-1 min-w-0">
            <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[#847C99]" />
            <input
              type="search"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="Search events by title..."
              aria-label="Search events"
              className="h-11 w-full rounded-xl border border-transparent bg-[#F6F4FA] pl-10 pr-4 text-sm text-[#161224] placeholder:text-[#847C99] transition-all focus:border-[#D7CAFF] focus:bg-white focus:outline-none focus:ring-3 focus:ring-[#F1ECFF]"
            />
          </div>

          <div className="relative sm:w-48 lg:w-52">
            <MapPin className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[#847C99]" />
            <input
              type="text"
              value={city}
              onChange={(e) => {
                setCity(e.target.value);
                setPage(1);
              }}
              placeholder="City (e.g. Ahmedabad)"
              aria-label="Filter by city"
              className="h-11 w-full rounded-xl border border-transparent bg-[#F6F4FA] pl-10 pr-3 text-sm text-[#161224] placeholder:text-[#847C99] transition-all focus:border-[#D7CAFF] focus:bg-white focus:outline-none focus:ring-3 focus:ring-[#F1ECFF]"
            />
          </div>

          <Button
            variant={activeAdvancedCount > 0 ? 'soft' : 'outline'}
            size="lg"
            aria-expanded={filtersOpen}
            onClick={() => setFiltersOpen(true)}
            className="sm:w-auto"
          >
            <SlidersHorizontal className="h-4 w-4" />
            <span>Filters</span>
            {activeAdvancedCount > 0 && (
              <span className="ml-0.5 flex h-5 w-5 items-center justify-center rounded-full bg-[#6D4AFF] text-[10px] font-bold text-white">
                {activeAdvancedCount}
              </span>
            )}
          </Button>
        </div>
      </section>

      {/* Catalog section */}
      <section className="mx-auto max-w-7xl px-4 pb-12 sm:px-6 lg:px-8">
        {/* Category pill track */}
        <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
          {categories.length > 0 && (
            <div className="no-scrollbar flex max-w-full items-center gap-2 overflow-x-auto pb-1">
              <button
                type="button"
                onClick={() => {
                  setCategoryId('');
                  setPage(1);
                }}
                className={cn(
                  'shrink-0 rounded-full px-4 py-1.5 text-xs font-semibold transition-all duration-150',
                  categoryId === ''
                    ? 'bg-[#161224] text-white shadow-xs'
                    : 'border border-[#E6E2EE] bg-white text-[#5B546D] hover:border-[#D7CAFF] hover:text-[#161224]',
                )}
              >
                All categories
              </button>
              {categories.map((cat) => (
                <button
                  key={cat.id}
                  type="button"
                  onClick={() => {
                    setCategoryId(String(cat.id));
                    setPage(1);
                  }}
                  className={cn(
                    'shrink-0 rounded-full px-4 py-1.5 text-xs font-semibold transition-all duration-150',
                    categoryId === String(cat.id)
                      ? 'bg-[#6D4AFF] text-white shadow-xs'
                      : 'border border-[#E6E2EE] bg-white text-[#5B546D] hover:border-[#D7CAFF] hover:text-[#161224]',
                  )}
                >
                  {cat.name}
                </button>
              ))}
            </div>
          )}

          <div className="flex items-center gap-3 text-xs text-[#5B546D]">
            {eventsQuery.data && (
              <span className="tabular-nums">
                <strong className="font-semibold text-[#161224]">{eventsQuery.data.total}</strong>{' '}
                upcoming {eventsQuery.data.total === 1 ? 'event' : 'events'}
              </span>
            )}
            {hasActiveFilters && (
              <Button variant="ghost" size="sm" onClick={resetFilters}>
                <RotateCcw className="h-3.5 w-3.5" />
                Reset
              </Button>
            )}
          </div>
        </div>

        {eventsQuery.isError && (
          <ErrorBanner
            message={getErrorMessage(eventsQuery.error)}
            onRetry={() => eventsQuery.refetch()}
            className="mb-6"
          />
        )}

        {eventsQuery.isLoading ? (
          <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {Array.from({ length: 6 }).map((_, i) => (
              <div key={i} className="bento-card overflow-hidden">
                <Skeleton className="aspect-[16/10] w-full rounded-none" />
                <div className="space-y-3 p-5">
                  <Skeleton className="h-4 w-20 rounded-full" />
                  <Skeleton className="h-5 w-4/5" />
                  <Skeleton className="h-4 w-2/3" />
                </div>
              </div>
            ))}
          </div>
        ) : events.length === 0 ? (
          <EmptyState
            icon={<CalendarSearch className="h-6 w-6" />}
            title="No upcoming events match your search"
            description="Try adjusting keywords, clearing the city filter, or picking another category."
            action={
              hasActiveFilters ? (
                <Button variant="outline" onClick={resetFilters}>
                  Reset all filters
                </Button>
              ) : undefined
            }
          />
        ) : (
          <>
            {/* Adaptive Bento Grid: highlights the next upcoming event across 2 columns on desktop */}
            <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
              {events.map((event, idx) => (
                <EventCard
                  key={event.id}
                  event={event}
                  featured={showFeaturedFirst && idx === 0}
                />
              ))}
            </div>

            {eventsQuery.data && (
              <Pagination
                page={eventsQuery.data.page}
                pageSize={eventsQuery.data.page_size}
                total={eventsQuery.data.total}
                onPageChange={(next) => {
                  setPage(next);
                  window.scrollTo({ top: 180, behavior: 'smooth' });
                }}
              />
            )}
          </>
        )}
      </section>

      {/* Adaptive Filter Modal (Bottom Sheet on mobile, Dialog on tablet/desktop) */}
      <Modal
        open={filtersOpen}
        onClose={() => setFiltersOpen(false)}
        title="Filter Events"
        description="Narrow results by date range and sorting preference."
        footer={
          <>
            <Button
              variant="ghost"
              onClick={() => {
                setDateFrom('');
                setDateTo('');
                setSortBy('start_datetime');
                setOrder('asc');
                setPage(1);
              }}
            >
              Reset dates
            </Button>
            <Button onClick={() => setFiltersOpen(false)}>Apply filters</Button>
          </>
        }
      >
        {filterFields}
      </Modal>
    </div>
  );
}
