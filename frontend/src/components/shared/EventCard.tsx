import { useEffect, useState } from 'react';
import { resolveBannerUrl } from '@/api/events';
import { Link } from 'react-router-dom';
import { ArrowUpRight, Calendar, MapPin, Sparkles } from 'lucide-react';
import { cn, formatEventDate, formatEventTime } from '@/lib/format';
import type { PublicEventRead } from '@/types/api';

/**
 * Calm, refined lavender-neutral editorial fallback artwork when a banner URL is absent or fails to load.
 * Deliberately avoids loud rainbow gradients.
 */
export function EventBannerFallback({
  title,
  category,
  featured = false,
}: {
  title: string;
  category?: string;
  featured?: boolean;
}) {
  const palettes = [
    'from-[#F3EEFF] via-[#EAE2FF] to-[#DFD5FF] text-[#2B1B68]',
    'from-[#F1EFF8] via-[#E5E1F3] to-[#D8D1EC] text-[#241C40]',
    'from-[#F5F2FF] via-[#ECE7FF] to-[#E2DCFA] text-[#2F1E73]',
  ];
  const idx =
    Math.abs(title.split('').reduce((sum, ch) => sum + ch.charCodeAt(0), 0)) % palettes.length;

  return (
    <div
      className={cn(
        'relative flex h-full w-full flex-col justify-between overflow-hidden bg-gradient-to-br p-5 sm:p-6',
        palettes[idx],
      )}
    >
      {/* Subtle architectural rings */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -right-10 -top-10 h-40 w-40 rounded-full border border-[#6D4AFF]/12 bg-white/25"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute -bottom-12 -left-8 h-36 w-36 rounded-full border border-[#6D4AFF]/10 bg-[#6D4AFF]/[0.05]"
      />

      <div className="relative z-10 flex items-center justify-between gap-2">
        <span className="inline-flex h-8 w-8 items-center justify-center rounded-xl bg-white/75 text-[#6D4AFF] shadow-[0_1px_4px_rgba(22,18,36,0.06)] backdrop-blur-xs">
          <Sparkles className="h-4 w-4" />
        </span>
        {category && (
          <span className="rounded-full bg-white/75 px-2.5 py-0.5 text-[11px] font-semibold text-[#5B38F5] backdrop-blur-xs">
            {category}
          </span>
        )}
      </div>

      <p
        className={cn(
          'relative z-10 font-display font-bold tracking-tight leading-tight line-clamp-2',
          featured ? 'text-2xl sm:text-3xl' : 'text-xl',
        )}
      >
        {title}
      </p>
    </div>
  );
}

export function EventCard({
  event,
  featured = false,
}: {
  event: PublicEventRead;
  featured?: boolean;
}) {
  const [imgFailed, setImgFailed] = useState(false);

  useEffect(() => {
    setImgFailed(false);
  }, [event.banner_image_url]);

  return (
    <Link
      to={`/events/${event.id}`}
      className={cn(
        'bento-card-interactive group flex overflow-hidden min-w-0',
        featured ? 'flex-col lg:flex-row lg:col-span-2' : 'flex-col',
      )}
    >
      {/* Visual media */}
      <div
        className={cn(
          'relative overflow-hidden bg-[#F3F1F7] shrink-0',
          featured
            ? 'aspect-[16/10] w-full lg:aspect-auto lg:min-h-[260px] lg:w-[54%]'
            : 'aspect-[16/10] w-full',
        )}
      >
        {event.banner_image_url && !imgFailed ? (
          <>
            <img
              src={resolveBannerUrl(event.banner_image_url)}
              alt={event.title}
              loading="lazy"
              className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-[1.03]"
              onError={() => setImgFailed(true)}
            />
            <span className="absolute left-3 top-3 rounded-full bg-white/90 px-2.5 py-1 text-[11px] font-semibold text-[#5B38F5] shadow-xs backdrop-blur-sm">
              {event.category.name}
            </span>
          </>
        ) : (
          <EventBannerFallback
            title={event.title}
            category={event.category.name}
            featured={featured}
          />
        )}
      </div>

      {/* Content */}
      <div className={cn('flex flex-1 flex-col min-w-0', featured ? 'p-5 sm:p-7' : 'p-4 sm:p-5')}>
        <div className="flex items-center gap-2">
          <span className="inline-flex items-center rounded-full bg-[#F1ECFF] px-2.5 py-0.5 text-[11px] font-semibold text-[#5B38F5]">
            {event.category.name}
          </span>
          {featured && (
            <span className="text-[11px] font-semibold uppercase tracking-wider text-[#847C99]">
              Next Up
            </span>
          )}
        </div>

        <h3
          className={cn(
            'mt-2.5 font-display font-bold tracking-tight text-[#161224] transition-colors group-hover:text-[#6D4AFF] line-clamp-2',
            featured ? 'text-xl sm:text-2xl' : 'text-base sm:text-[17px]',
          )}
        >
          {event.title}
        </h3>

        {featured && event.description && (
          <p className="mt-2 line-clamp-2 text-sm leading-relaxed text-[#5B546D]">
            {event.description}
          </p>
        )}

        <div className="mt-4 space-y-2 text-xs text-[#5B546D]">
          <div className="flex items-center gap-2 min-w-0">
            <Calendar className="h-3.5 w-3.5 shrink-0 text-[#6D4AFF]" />
            <span className="truncate font-medium">
              {formatEventDate(event.start_datetime, event.timezone)} ·{' '}
              {formatEventTime(event.start_datetime, event.timezone)}
            </span>
          </div>
          <div className="flex items-center gap-2 min-w-0">
            <MapPin className="h-3.5 w-3.5 shrink-0 text-[#847C99]" />
            <span className="truncate">
              {event.venue_name}, {event.city}
            </span>
          </div>
        </div>

        <div className="mt-auto flex items-center justify-between border-t border-[#F1EEF6] pt-4 mt-5">
          <span className="text-xs font-semibold text-[#6D4AFF]">Explore &amp; Book</span>
          <span className="flex h-7 w-7 items-center justify-center rounded-full bg-[#F3F1F7] text-[#5B546D] transition-all duration-150 group-hover:bg-[#6D4AFF] group-hover:text-white">
            <ArrowUpRight className="h-3.5 w-3.5" />
          </span>
        </div>
      </div>
    </Link>
  );
}
