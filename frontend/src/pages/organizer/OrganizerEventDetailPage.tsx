import { useEffect, useState } from 'react';
import { resolveBannerUrl } from '@/api/events';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import {
  AlertTriangle,
  ArrowLeft,
  Calendar,
  CalendarClock,
  CheckCircle2,
  Edit3,
  ExternalLink,
  ImagePlus,
  MapPin,
  Plus,
  QrCode,
  Send,
  Ticket,
  Trash2,
} from 'lucide-react';
import { cancelEvent, deleteEvent, getEvent, rescheduleEvent, submitEvent } from '@/api/events';
import { createTicketType, listOrganizerTicketTypes, updateTicketType } from '@/api/ticketTypes';
import { getEventCheckInStats, listEventCheckIns, listEventTickets } from '@/api/tickets';
import { EventBannerFallback } from '@/components/shared/EventCard';
import { EventBannerModal } from '@/components/shared/EventBannerModal';
import { Badge, StatusBadge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader, StatCard } from '@/components/ui/Card';
import { Input, Select, Textarea } from '@/components/ui/FormControls';
import { ErrorBanner, PageHeader, PageLoader, Pagination } from '@/components/ui/Feedback';
import { Modal } from '@/components/ui/Modal';
import { ResponsiveDataView } from '@/components/ui/ResponsiveDataView';
import {
  cn,
  formatDateTime,
  formatEventDate,
  formatEventTime,
  formatINR,
  formatPercent,
  isoToLocalInput,
  localInputToIsoWithOffset,
} from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';
import type { OrganizerTicketTypeRead, TicketDisplayStatus } from '@/types/api';

type DetailTab = 'overview' | 'ticket-types' | 'tickets' | 'check-ins';

export function OrganizerEventDetailPage() {
  const { eventId } = useParams();
  const id = Number(eventId);
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [tab, setTab] = useState<DetailTab>('overview');
  const [ticketStatus, setTicketStatus] = useState<TicketDisplayStatus | ''>('');
  const [ticketsPage, setTicketsPage] = useState(1);
  const [scansPage, setScansPage] = useState(1);

  const [deleteOpen, setDeleteOpen] = useState(false);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [bannerOpen, setBannerOpen] = useState(false);
  const [bannerFailed, setBannerFailed] = useState(false);
  const [rescheduleOpen, setRescheduleOpen] = useState(false);
  const [newStart, setNewStart] = useState('');
  const [newEnd, setNewEnd] = useState('');

  const [ttModalOpen, setTtModalOpen] = useState(false);
  const [editingTt, setEditingTt] = useState<OrganizerTicketTypeRead | null>(null);
  const [ttForm, setTtForm] = useState({
    name: '',
    description: '',
    priceRupees: '0',
    quantity_total: '100',
    sale_starts_at: '',
    sale_ends_at: '',
    is_active: true,
  });

  const eventQuery = useQuery({
    queryKey: ['event', id],
    queryFn: () => getEvent(id),
    enabled: Number.isFinite(id) && id > 0,
  });

  const event = eventQuery.data;

  useEffect(() => {
    setBannerFailed(false);
  }, [event?.banner_image_url]);

  const ticketTypesQuery = useQuery({
    queryKey: ['organizer-ticket-types', id],
    queryFn: () => listOrganizerTicketTypes(id),
    enabled: tab === 'ticket-types' || tab === 'overview',
  });

  const statsQuery = useQuery({
    queryKey: ['event-checkin-stats', id],
    queryFn: () => getEventCheckInStats(id),
    enabled: tab === 'check-ins' || tab === 'overview',
  });

  const eventTicketsQuery = useQuery({
    queryKey: ['event-tickets', id, ticketStatus, ticketsPage],
    queryFn: () =>
      listEventTickets(id, {
        page: ticketsPage,
        page_size: 20,
        status: ticketStatus || undefined,
      }),
    enabled: tab === 'tickets',
  });

  const scanLogsQuery = useQuery({
    queryKey: ['event-check-ins', id, scansPage],
    queryFn: () => listEventCheckIns(id, scansPage, 20),
    enabled: tab === 'check-ins',
  });

  const invalidateEvent = () => {
    queryClient.invalidateQueries({ queryKey: ['event', id] });
    queryClient.invalidateQueries({ queryKey: ['my-events'] });
    queryClient.invalidateQueries({ queryKey: ['organizer-ticket-types', id] });
    queryClient.invalidateQueries({ queryKey: ['event-checkin-stats', id] });
  };

  const submitMutation = useMutation({
    mutationFn: () => submitEvent(id),
    onSuccess: () => {
      toast.success('Event submitted for admin approval!');
      invalidateEvent();
    },
    onError: (err) => toast.error(getErrorMessage(err)),
  });

  const deleteMutation = useMutation({
    mutationFn: () => deleteEvent(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['my-events'] });
      toast.success('Event deleted.');
      navigate('/organizer/events');
    },
    onError: (err) => toast.error(getErrorMessage(err)),
  });

  const cancelMutation = useMutation({
    mutationFn: () => cancelEvent(id),
    onSuccess: () => {
      setCancelOpen(false);
      toast.success('Event cancelled. Any paid bookings have refunds queued.');
      invalidateEvent();
    },
    onError: (err) => toast.error(getErrorMessage(err)),
  });

  const rescheduleMutation = useMutation({
    mutationFn: () =>
      rescheduleEvent(id, {
        start_datetime: localInputToIsoWithOffset(newStart),
        end_datetime: localInputToIsoWithOffset(newEnd),
      }),
    onSuccess: () => {
      setRescheduleOpen(false);
      toast.success('Event rescheduled. Ticket holders will be notified.');
      invalidateEvent();
    },
    onError: (err) => toast.error(getErrorMessage(err)),
  });

  const saveTtMutation = useMutation({
    mutationFn: async () => {
      const pricePaise = Math.round(Number(ttForm.priceRupees) * 100);
      const qty = Number(ttForm.quantity_total);
      if (!Number.isFinite(pricePaise) || pricePaise < 0) throw new Error('Enter a valid price (≥ 0)');
      if (!Number.isInteger(qty) || qty < 1) throw new Error('Quantity must be at least 1');

      const base = {
        name: ttForm.name.trim(),
        description: ttForm.description.trim() || null,
        price_paise: pricePaise,
        quantity_total: qty,
        sale_starts_at: ttForm.sale_starts_at ? localInputToIsoWithOffset(ttForm.sale_starts_at) : null,
        sale_ends_at: ttForm.sale_ends_at ? localInputToIsoWithOffset(ttForm.sale_ends_at) : null,
      };
      return editingTt
        ? updateTicketType(editingTt.id, { ...base, is_active: ttForm.is_active })
        : createTicketType(id, base);
    },
    onSuccess: () => {
      setTtModalOpen(false);
      toast.success(editingTt ? 'Ticket type updated.' : 'Ticket type created.');
      queryClient.invalidateQueries({ queryKey: ['organizer-ticket-types', id] });
      queryClient.invalidateQueries({ queryKey: ['event-ticket-types', id] });
    },
    onError: (err) => toast.error(getErrorMessage(err)),
  });

  const openCreateTt = () => {
    setEditingTt(null);
    setTtForm({
      name: '',
      description: '',
      priceRupees: '499',
      quantity_total: '100',
      sale_starts_at: '',
      sale_ends_at: '',
      is_active: true,
    });
    setTtModalOpen(true);
  };

  const openEditTt = (tt: OrganizerTicketTypeRead) => {
    setEditingTt(tt);
    setTtForm({
      name: tt.name,
      description: tt.description || '',
      priceRupees: String(tt.price_paise / 100),
      quantity_total: String(tt.quantity_total),
      sale_starts_at: isoToLocalInput(tt.sale_starts_at),
      sale_ends_at: isoToLocalInput(tt.sale_ends_at),
      is_active: tt.is_active,
    });
    setTtModalOpen(true);
  };

  if (eventQuery.isLoading) return <PageLoader label="Loading event workspace..." />;
  if (eventQuery.isError || !event) {
    return (
      <div className="max-w-3xl">
        <ErrorBanner message={getErrorMessage(eventQuery.error, 'Event not found.')} />
        <Link
          to="/organizer/events"
          className="mt-4 inline-flex items-center gap-2 text-sm font-medium text-[#6D4AFF]"
        >
          <ArrowLeft className="h-4 w-4" /> Back to My Events
        </Link>
      </div>
    );
  }

  const canEdit = event.status === 'draft' || event.status === 'rejected';
  const isPublished = event.status === 'published';
  const hasEnded = new Date(event.end_datetime).getTime() <= Date.now();
  const hasStarted = new Date(event.start_datetime).getTime() <= Date.now();
  const canAddTickets = isPublished && !hasEnded;
  const canCancel = ['draft', 'pending_approval', 'rejected', 'published'].includes(event.status);
  const canEditBanner = !['cancelled', 'completed'].includes(event.status);
  const canReschedule = isPublished && !hasStarted;
  const stats = statsQuery.data;

  return (
    <div>
      <Link
        to="/organizer/events"
        className="mb-4 inline-flex items-center gap-1.5 rounded-full border border-[#E6E2EE] bg-white px-3 py-1.5 text-xs font-medium text-[#5B546D] hover:border-[#D7CAFF] hover:text-[#161224]"
      >
        <ArrowLeft className="h-3.5 w-3.5" /> Back to My Events
      </Link>

      <PageHeader
        title={event.title}
        description={`${formatEventDate(event.start_datetime, event.timezone)} · ${event.venue_name}, ${event.city}`}
        actions={
          <>
            <StatusBadge status={event.status} className="px-3 py-1 text-xs" />
            {isPublished && (
              <Link to={`/events/${event.id}`} target="_blank">
                <Button variant="outline" size="sm">
                  <ExternalLink className="h-3.5 w-3.5" />
                  Public Page
                </Button>
              </Link>
            )}
            {isPublished && !hasEnded && (
              <Link to={`/check-in?event_id=${event.id}`}>
                <Button size="sm">
                  <QrCode className="h-3.5 w-3.5" />
                  Open Scanner
                </Button>
              </Link>
            )}
          </>
        }
      />

      {event.status === 'rejected' && event.rejection_reason && (
        <div className="mb-5 flex items-start gap-3 rounded-2xl border border-[#F9C6D0] bg-[#FFF1F3] px-4 py-3.5 text-sm text-[#991F38]">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[#C93654]" />
          <div>
            <p className="font-semibold">Changes requested by administrator</p>
            <p className="mt-0.5">{event.rejection_reason}</p>
          </div>
        </div>
      )}

      {/* Bento lifecycle stepper */}
      <Card className="mb-5 p-3.5 sm:p-4">
        <div className="grid grid-cols-2 gap-2.5 text-xs sm:grid-cols-4">
          {[
            { label: '1. Create Draft', done: true },
            {
              label: '2. Admin Review',
              done: ['pending_approval', 'published', 'completed'].includes(event.status),
            },
            { label: '3. Published', done: ['published', 'completed'].includes(event.status) },
            { label: '4. Ticket Types', done: (ticketTypesQuery.data?.length ?? 0) > 0 },
          ].map((step) => (
            <div
              key={step.label}
              className={cn(
                'flex items-center gap-2 rounded-xl px-3 py-2 font-semibold',
                step.done ? 'bg-[#ECFDF5] text-[#0B6646]' : 'bg-[#FAF9FC] text-[#847C99]',
              )}
            >
              <CheckCircle2
                className={cn('h-4 w-4 shrink-0', step.done ? 'text-[#0F8A5F]' : 'text-[#D3CDE0]')}
              />
              <span className="truncate">{step.label}</span>
            </div>
          ))}
        </div>
      </Card>

      {/* Adaptive segmented pill tabs (2x2 on phones, single row on tablet/desktop) */}
      <div className="mb-5 grid w-full grid-cols-2 gap-1.5 rounded-2xl border border-[#E6E2EE] bg-white p-1.5 sm:flex sm:w-fit">
        {(
          [
            { key: 'overview', label: 'Overview' },
            { key: 'ticket-types', label: 'Ticket Types' },
            { key: 'tickets', label: 'Issued Tickets' },
            { key: 'check-ins', label: 'Check-ins & Logs' },
          ] as Array<{ key: DetailTab; label: string }>
        ).map((t) => (
          <button
            key={t.key}
            type="button"
            onClick={() => setTab(t.key)}
            className={cn(
              'shrink-0 rounded-xl px-3.5 py-2 text-xs font-semibold transition-all duration-150',
              tab === t.key
                ? 'bg-[#F1ECFF] text-[#5B38F5]'
                : 'text-[#5B546D] hover:bg-[#FAF9FC] hover:text-[#161224]',
            )}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* Overview */}
      {tab === 'overview' && (
        <div className="space-y-5">
          {/* Event Banner / Photo card — editable on draft, rejected, pending, AND published events */}
          <Card className="overflow-hidden">
            <div className="relative aspect-[16/7] w-full bg-[#F3F1F7] sm:aspect-[21/7]">
              {event.banner_image_url && !bannerFailed ? (
                <img
                  src={resolveBannerUrl(event.banner_image_url)}
                  alt={`${event.title} banner`}
                  className="h-full w-full object-cover"
                  onError={() => setBannerFailed(true)}
                />
              ) : (
                <EventBannerFallback title={event.title} category={event.category.name} featured />
              )}
              {canEditBanner && (
                <div className="absolute bottom-3 right-3 sm:bottom-4 sm:right-4">
                  <Button
                    size="sm"
                    variant="outline"
                    className="bg-white/92 backdrop-blur-sm border-[#E6E2EE] shadow-sm hover:bg-white"
                    onClick={() => setBannerOpen(true)}
                  >
                    <ImagePlus className="h-3.5 w-3.5 text-[#6D4AFF]" />
                    {event.banner_image_url ? 'Change Banner' : 'Add Banner Photo'}
                  </Button>
                </div>
              )}
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3 text-xs text-[#5B546D]">
              <span>
                {event.banner_image_url && !bannerFailed
                  ? 'Displayed on the public catalog and event detail page.'
                  : event.banner_image_url && bannerFailed
                    ? 'Current banner URL could not load — upload a photo or replace the link.'
                    : 'No banner photo uploaded yet. Using Eventora default artwork.'}
              </span>
              {canEditBanner && (
                <button
                  type="button"
                  onClick={() => setBannerOpen(true)}
                  className="font-semibold text-[#6D4AFF] hover:text-[#5B38F5]"
                >
                  {event.banner_image_url ? 'Update photo' : 'Upload photo'}
                </button>
              )}
            </div>
          </Card>

          {stats && (
            <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
              <StatCard label="Total Issued" value={stats.total_tickets} icon={<Ticket className="h-5 w-5" />} tone="indigo" />
              <StatCard label="Checked In" value={stats.checked_in} icon={<CheckCircle2 className="h-5 w-5" />} tone="emerald" />
              <StatCard label="Valid / Pending" value={stats.valid} icon={<QrCode className="h-5 w-5" />} tone="amber" />
              <StatCard label="Attendance" value={formatPercent(stats.attendance_rate)} icon={<Calendar className="h-5 w-5" />} tone="slate" />
            </div>
          )}

          <Card>
            <CardHeader title="Event Details & Actions" />
            <CardContent className="space-y-5">
              <div className="grid grid-cols-1 gap-4 text-sm sm:grid-cols-2">
                <div className="flex items-start gap-2.5">
                  <Calendar className="mt-0.5 h-4 w-4 text-[#6D4AFF]" />
                  <div>
                    <p className="font-semibold text-[#161224]">
                      {formatEventDate(event.start_datetime, event.timezone)}
                    </p>
                    <p className="text-xs text-[#5B546D]">
                      {formatEventTime(event.start_datetime, event.timezone)} –{' '}
                      {formatEventTime(event.end_datetime, event.timezone)} ({event.timezone})
                    </p>
                  </div>
                </div>
                <div className="flex items-start gap-2.5">
                  <MapPin className="mt-0.5 h-4 w-4 text-[#847C99]" />
                  <div>
                    <p className="font-semibold text-[#161224]">{event.venue_name}</p>
                    <p className="text-xs text-[#5B546D]">
                      {event.address}, {event.city}, {event.state}, {event.country}
                    </p>
                  </div>
                </div>
              </div>

              <p className="whitespace-pre-line border-t border-[#F1EEF6] pt-4 text-sm leading-relaxed text-[#5B546D]">
                {event.description}
              </p>

              <div className="flex flex-wrap items-center gap-2 border-t border-[#F1EEF6] pt-4">
                {canEdit && (
                  <>
                    <Link to={`/organizer/events/${event.id}/edit`}>
                      <Button variant="outline">
                        <Edit3 className="h-4 w-4" />
                        Edit Draft
                      </Button>
                    </Link>
                    <Button loading={submitMutation.isPending} onClick={() => submitMutation.mutate()}>
                      <Send className="h-4 w-4" />
                      Submit for Approval
                    </Button>
                    <Button
                      variant="outline"
                      className="text-[#C93654] border-[#F9C6D0] hover:bg-[#FFF1F3]"
                      onClick={() => setDeleteOpen(true)}
                    >
                      <Trash2 className="h-4 w-4" />
                      Delete
                    </Button>
                  </>
                )}
                {canReschedule && (
                  <Button
                    variant="outline"
                    onClick={() => {
                      setNewStart(isoToLocalInput(event.start_datetime));
                      setNewEnd(isoToLocalInput(event.end_datetime));
                      setRescheduleOpen(true);
                    }}
                  >
                    <CalendarClock className="h-4 w-4" />
                    Reschedule
                  </Button>
                )}
                {canCancel && (
                  <Button
                    variant="outline"
                    className="sm:ml-auto text-[#C93654] border-[#F9C6D0] hover:bg-[#FFF1F3]"
                    onClick={() => setCancelOpen(true)}
                  >
                    Cancel Event
                  </Button>
                )}
              </div>
            </CardContent>
          </Card>
        </div>
      )}

      {/* Ticket Types */}
      {tab === 'ticket-types' && (
        <Card>
          <CardHeader
            title="Ticket Types & Inventory"
            description={
              canAddTickets
                ? 'Price edits apply to future bookings only. Total cannot drop below reserved + sold.'
                : 'Ticket types can only be managed while the event is published and has not ended.'
            }
            action={
              <Button disabled={!canAddTickets} size="sm" onClick={openCreateTt}>
                <Plus className="h-4 w-4" />
                Add Tier
              </Button>
            }
          />
          <CardContent>
            {!canAddTickets && (
              <div className="mb-4 rounded-xl border border-[#FDE6A8] bg-[#FFFBEB] px-4 py-3 text-xs text-[#925406]">
                Current status is <strong>{event.status}</strong>. Submit this event and await admin
                approval to configure ticket tiers.
              </div>
            )}
            <ResponsiveDataView
              data={ticketTypesQuery.data ?? []}
              keyExtractor={(tt) => tt.id}
              empty={<p className="py-8 text-center text-sm text-[#847C99]">No ticket tiers yet.</p>}
              columns={[
                {
                  key: 'name',
                  header: 'Tier',
                  render: (tt) => (
                    <div>
                      <p className="font-semibold text-[#161224]">{tt.name}</p>
                      {tt.description && <p className="text-xs text-[#847C99]">{tt.description}</p>}
                    </div>
                  ),
                },
                {
                  key: 'price',
                  header: 'Price',
                  align: 'right',
                  render: (tt) => (
                    <span className="font-semibold tabular-nums">
                      {formatINR(tt.price_paise, { showFree: true })}
                    </span>
                  ),
                },
                {
                  key: 'total',
                  header: 'Total',
                  align: 'right',
                  render: (tt) => <span className="tabular-nums">{tt.quantity_total}</span>,
                },
                {
                  key: 'reserved',
                  header: 'Held',
                  align: 'right',
                  render: (tt) => <span className="tabular-nums text-[#B46A08]">{tt.quantity_reserved}</span>,
                },
                {
                  key: 'sold',
                  header: 'Sold',
                  align: 'right',
                  render: (tt) => <span className="tabular-nums text-[#0F8A5F]">{tt.quantity_sold}</span>,
                },
                {
                  key: 'avail',
                  header: 'Left',
                  align: 'right',
                  render: (tt) => <span className="font-bold tabular-nums">{tt.quantity_available}</span>,
                },
                {
                  key: 'state',
                  header: 'State',
                  render: (tt) =>
                    !tt.is_active ? (
                      <Badge tone="slate">Inactive</Badge>
                    ) : tt.on_sale ? (
                      <Badge tone="emerald">On sale</Badge>
                    ) : (
                      <Badge tone="amber">Off window</Badge>
                    ),
                },
                {
                  key: 'act',
                  header: 'Action',
                  align: 'right',
                  render: (tt) => (
                    <Button variant="ghost" size="sm" disabled={!canAddTickets} onClick={() => openEditTt(tt)}>
                      Edit
                    </Button>
                  ),
                },
              ]}
              renderMobileCard={(tt) => (
                <div className="space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="font-display text-sm font-bold text-[#161224]">{tt.name}</p>
                      <p className="font-display text-base font-extrabold text-[#6D4AFF] tabular-nums">
                        {formatINR(tt.price_paise, { showFree: true })}
                      </p>
                    </div>
                    {!tt.is_active ? (
                      <Badge tone="slate">Inactive</Badge>
                    ) : tt.on_sale ? (
                      <Badge tone="emerald">On sale</Badge>
                    ) : (
                      <Badge tone="amber">Off window</Badge>
                    )}
                  </div>
                  <div className="grid grid-cols-4 gap-2 text-center text-xs">
                    <div className="rounded-lg bg-[#FAF9FC] p-2">
                      <p className="font-bold tabular-nums">{tt.quantity_total}</p>
                      <p className="text-[10px] text-[#847C99]">Total</p>
                    </div>
                    <div className="rounded-lg bg-[#FFFBEB] p-2">
                      <p className="font-bold tabular-nums text-[#B46A08]">{tt.quantity_reserved}</p>
                      <p className="text-[10px] text-[#925406]">Held</p>
                    </div>
                    <div className="rounded-lg bg-[#ECFDF5] p-2">
                      <p className="font-bold tabular-nums text-[#0F8A5F]">{tt.quantity_sold}</p>
                      <p className="text-[10px] text-[#0B6646]">Sold</p>
                    </div>
                    <div className="rounded-lg bg-[#F1ECFF] p-2">
                      <p className="font-bold tabular-nums text-[#5B38F5]">{tt.quantity_available}</p>
                      <p className="text-[10px] text-[#5B38F5]">Left</p>
                    </div>
                  </div>
                  <Button variant="outline" size="sm" fullWidth disabled={!canAddTickets} onClick={() => openEditTt(tt)}>
                    Edit Tier
                  </Button>
                </div>
              )}
            />
          </CardContent>
        </Card>
      )}

      {/* Issued Tickets */}
      {tab === 'tickets' && (
        <Card>
          <CardHeader
            title="Issued Tickets"
            description="Buyer personal details are hidden for privacy."
            action={
              <div className="w-44">
                <Select
                  value={ticketStatus}
                  onChange={(e) => {
                    setTicketStatus(e.target.value as TicketDisplayStatus | '');
                    setTicketsPage(1);
                  }}
                >
                  <option value="">All statuses</option>
                  <option value="valid">Valid</option>
                  <option value="checked_in">Checked In</option>
                  <option value="cancelled">Cancelled</option>
                  <option value="expired">Expired</option>
                </Select>
              </div>
            }
          />
          <CardContent>
            {eventTicketsQuery.isError && (
              <ErrorBanner message={getErrorMessage(eventTicketsQuery.error)} className="mb-4" />
            )}
            <ResponsiveDataView
              data={eventTicketsQuery.data?.items ?? []}
              keyExtractor={(tk) => tk.id}
              empty={
                <p className="py-8 text-center text-sm text-[#847C99]">
                  No tickets match this filter.
                </p>
              }
              columns={[
                {
                  key: 'code',
                  header: 'Ticket Code',
                  render: (tk) => <span className="font-mono text-xs font-semibold text-[#161224]">{tk.ticket_code}</span>,
                },
                { key: 'type', header: 'Tier', render: (tk) => <span>{tk.ticket_type_name}</span> },
                { key: 'status', header: 'Status', render: (tk) => <StatusBadge status={tk.status} /> },
                {
                  key: 'issued',
                  header: 'Issued',
                  render: (tk) => <span className="text-xs text-[#5B546D]">{formatDateTime(tk.issued_at, event.timezone)}</span>,
                },
                {
                  key: 'checked',
                  header: 'Checked In',
                  render: (tk) => <span className="text-xs text-[#5B546D]">{formatDateTime(tk.checked_in_at, event.timezone)}</span>,
                },
              ]}
              renderMobileCard={(tk) => (
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-xs font-bold text-[#161224]">{tk.ticket_code}</span>
                    <StatusBadge status={tk.status} />
                  </div>
                  <p className="text-xs font-medium text-[#5B546D]">{tk.ticket_type_name}</p>
                  <p className="text-[11px] text-[#847C99]">
                    Issued {formatDateTime(tk.issued_at, event.timezone)}
                  </p>
                </div>
              )}
            />
            {eventTicketsQuery.data && (
              <Pagination
                page={eventTicketsQuery.data.page}
                pageSize={eventTicketsQuery.data.page_size}
                total={eventTicketsQuery.data.total}
                onPageChange={setTicketsPage}
              />
            )}
          </CardContent>
        </Card>
      )}

      {/* Check-ins & Scan Logs */}
      {tab === 'check-ins' && (
        <div className="space-y-5">
          {stats && stats.by_ticket_type.length > 0 && (
            <Card>
              <CardHeader title="Attendance by Ticket Tier" />
              <CardContent className="space-y-3.5">
                {stats.by_ticket_type.map((row) => {
                  const pct = row.issued > 0 ? Math.round((row.checked_in / row.issued) * 100) : 0;
                  return (
                    <div key={row.ticket_type_id}>
                      <div className="mb-1.5 flex justify-between text-xs font-semibold">
                        <span className="text-[#161224]">{row.ticket_type_name}</span>
                        <span className="tabular-nums text-[#5B546D]">
                          {row.checked_in} / {row.issued} ({pct}%)
                        </span>
                      </div>
                      <div className="h-2 overflow-hidden rounded-full bg-[#F1ECFF]">
                        <div className="h-full rounded-full bg-[#6D4AFF]" style={{ width: `${pct}%` }} />
                      </div>
                    </div>
                  );
                })}
              </CardContent>
            </Card>
          )}

          <Card>
            <CardHeader
              title="Gate Scan History"
              description="Every check-in attempt (accepted and refused), newest first."
            />
            <CardContent>
              <ResponsiveDataView
                data={scanLogsQuery.data?.items ?? []}
                keyExtractor={(log) => log.id}
                empty={
                  <p className="py-8 text-center text-sm text-[#847C99]">
                    No scans recorded yet for this event.
                  </p>
                }
                columns={[
                  {
                    key: 'time',
                    header: 'Time',
                    render: (log) => <span className="text-xs text-[#5B546D]">{formatDateTime(log.scanned_at, event.timezone)}</span>,
                  },
                  {
                    key: 'code',
                    header: 'Ticket Code',
                    render: (log) => <span className="font-mono text-xs text-[#161224]">{log.ticket_code || '—'}</span>,
                  },
                  { key: 'result', header: 'Result', render: (log) => <StatusBadge status={log.result} /> },
                  {
                    key: 'staff',
                    header: 'Scanned By',
                    render: (log) => <span className="text-xs text-[#5B546D]">{log.scanned_by_name}</span>,
                  },
                ]}
                renderMobileCard={(log) => (
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="font-mono text-xs font-semibold text-[#161224]">
                        {log.ticket_code || 'Unknown token'}
                      </p>
                      <p className="mt-0.5 text-[11px] text-[#847C99]">
                        {formatDateTime(log.scanned_at, event.timezone)} · {log.scanned_by_name}
                      </p>
                    </div>
                    <StatusBadge status={log.result} />
                  </div>
                )}
              />
              {scanLogsQuery.data && (
                <Pagination
                  page={scanLogsQuery.data.page}
                  pageSize={scanLogsQuery.data.page_size}
                  total={scanLogsQuery.data.total}
                  onPageChange={setScansPage}
                />
              )}
            </CardContent>
          </Card>
        </div>
      )}

      {/* Modals / Bottom Sheets */}
      <EventBannerModal open={bannerOpen} onClose={() => setBannerOpen(false)} event={event} />

      <Modal
        open={deleteOpen}
        onClose={() => setDeleteOpen(false)}
        title="Delete draft event?"
        description="This permanently removes the draft."
        footer={
          <>
            <Button variant="outline" onClick={() => setDeleteOpen(false)}>Cancel</Button>
            <Button variant="danger" loading={deleteMutation.isPending} onClick={() => deleteMutation.mutate()}>
              Delete Event
            </Button>
          </>
        }
      >
        <p className="text-sm text-[#5B546D]">Are you sure you want to delete <strong>{event.title}</strong>?</p>
      </Modal>

      <Modal
        open={cancelOpen}
        onClose={() => setCancelOpen(false)}
        title="Cancel this event?"
        description="Published event cancellations automatically cancel bookings and queue full refunds."
        footer={
          <>
            <Button variant="outline" onClick={() => setCancelOpen(false)}>Keep Event</Button>
            <Button variant="danger" loading={cancelMutation.isPending} onClick={() => cancelMutation.mutate()}>
              Confirm Cancellation
            </Button>
          </>
        }
      >
        <p className="text-sm text-[#5B546D]">This action cannot be undone.</p>
      </Modal>

      <Modal
        open={rescheduleOpen}
        onClose={() => setRescheduleOpen(false)}
        title="Reschedule Event"
        description="Ticket holders are notified automatically of the updated schedule."
        footer={
          <>
            <Button variant="outline" onClick={() => setRescheduleOpen(false)}>Cancel</Button>
            <Button loading={rescheduleMutation.isPending} onClick={() => rescheduleMutation.mutate()}>
              Save New Schedule
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <Input type="datetime-local" label="New start date & time" value={newStart} onChange={(e) => setNewStart(e.target.value)} />
          <Input type="datetime-local" label="New end date & time" value={newEnd} onChange={(e) => setNewEnd(e.target.value)} />
        </div>
      </Modal>

      <Modal
        open={ttModalOpen}
        onClose={() => setTtModalOpen(false)}
        title={editingTt ? `Edit "${editingTt.name}"` : 'Add Ticket Tier'}
        footer={
          <>
            <Button variant="outline" onClick={() => setTtModalOpen(false)}>Cancel</Button>
            <Button loading={saveTtMutation.isPending} onClick={() => saveTtMutation.mutate()}>
              {editingTt ? 'Save Changes' : 'Create Tier'}
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <Input
            label="Tier name"
            required
            placeholder="General Admission / VIP"
            value={ttForm.name}
            onChange={(e) => setTtForm((p) => ({ ...p, name: e.target.value }))}
          />
          <Textarea
            label="Description (optional)"
            rows={2}
            value={ttForm.description}
            onChange={(e) => setTtForm((p) => ({ ...p, description: e.target.value }))}
          />
          <div className="grid grid-cols-2 gap-4">
            <Input
              type="number"
              min="0"
              step="0.01"
              label="Price (INR ₹)"
              hint="0 for free passes"
              value={ttForm.priceRupees}
              onChange={(e) => setTtForm((p) => ({ ...p, priceRupees: e.target.value }))}
            />
            <Input
              type="number"
              min="1"
              label="Total capacity"
              value={ttForm.quantity_total}
              onChange={(e) => setTtForm((p) => ({ ...p, quantity_total: e.target.value }))}
            />
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Input
              type="datetime-local"
              label="Sale starts (optional)"
              value={ttForm.sale_starts_at}
              onChange={(e) => setTtForm((p) => ({ ...p, sale_starts_at: e.target.value }))}
            />
            <Input
              type="datetime-local"
              label="Sale ends (optional)"
              value={ttForm.sale_ends_at}
              onChange={(e) => setTtForm((p) => ({ ...p, sale_ends_at: e.target.value }))}
            />
          </div>
          {editingTt && (
            <label className="flex items-center gap-2 text-sm text-[#5B546D]">
              <input
                type="checkbox"
                checked={ttForm.is_active}
                onChange={(e) => setTtForm((p) => ({ ...p, is_active: e.target.checked }))}
                className="h-4 w-4 rounded border-[#D3CDE0] text-[#6D4AFF] focus:ring-[#6D4AFF]"
              />
              Tier is active and visible to customers
            </label>
          )}
        </div>
      </Modal>
    </div>
  );
}
