import { useEffect, useRef, useState, type ChangeEvent } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { ArrowLeft, Image as ImageIcon, Upload, X } from 'lucide-react';
import { getAuthSessionId } from '@/api/client';
import {
  createEvent,
  getEvent,
  listCategories,
  updateEvent,
  resolveBannerUrl,
  uploadEventBanner,
} from '@/api/events';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { Input, Select, Textarea } from '@/components/ui/FormControls';
import { ErrorBanner, PageHeader, PageLoader } from '@/components/ui/Feedback';
import { COMMON_TIMEZONES, isoToLocalInput, localInputToIsoWithOffset } from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';

const MAX_BANNER_BYTES = 5 * 1024 * 1024;
const ACCEPTED_BANNER_TYPES = ['image/jpeg', 'image/png', 'image/webp'];

const eventSchema = z
  .object({
    title: z.string().trim().min(3, 'At least 3 characters').max(200),
    description: z.string().trim().min(10, 'At least 10 characters').max(5000),
    category_id: z.string().min(1, 'Select a category'),
    venue_name: z.string().trim().min(1, 'Venue name is required').max(200),
    address: z.string().trim().min(1, 'Address is required').max(300),
    city: z.string().trim().min(1, 'City is required').max(100),
    state: z.string().trim().min(1, 'State is required').max(100),
    country: z.string().trim().min(1, 'Country is required').max(100),
    start_datetime: z.string().min(1, 'Start date & time is required'),
    end_datetime: z.string().min(1, 'End date & time is required'),
    timezone: z.string().trim().min(1, 'Timezone is required'),
    banner_image_url: z
      .string()
      .trim()
      .refine(
        (v) => v === '' || /^https?:\/\/.+/.test(v),
        'Must be a valid http:// or https:// URL',
      ),
  })
  .refine(
    (data) => new Date(data.end_datetime).getTime() > new Date(data.start_datetime).getTime(),
    {
      path: ['end_datetime'],
      message: 'End time must be after start time',
    },
  );

type EventFormValues = z.infer<typeof eventSchema>;

export function EventFormPage() {
  const { eventId } = useParams();
  const isEdit = Boolean(eventId);
  const id = Number(eventId);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [bannerFile, setBannerFile] = useState<File | null>(null);
  const [bannerFilePreview, setBannerFilePreview] = useState<string | null>(null);
  const [bannerFileError, setBannerFileError] = useState<string | null>(null);

  const categoriesQuery = useQuery({
    queryKey: ['categories'],
    queryFn: listCategories,
    staleTime: 5 * 60_000,
  });

  const eventQuery = useQuery({
    queryKey: ['event', id],
    queryFn: () => getEvent(id),
    enabled: isEdit && Number.isFinite(id) && id > 0,
  });

  const {
    register,
    handleSubmit,
    reset,
    watch,
    formState: { errors },
  } = useForm<EventFormValues>({
    resolver: zodResolver(eventSchema),
    defaultValues: {
      title: '',
      description: '',
      category_id: '',
      venue_name: '',
      address: '',
      city: '',
      state: '',
      country: 'India',
      start_datetime: '',
      end_datetime: '',
      timezone: 'Asia/Kolkata',
      banner_image_url: '',
    },
  });

  useEffect(() => {
    if (isEdit && eventQuery.data) {
      const ev = eventQuery.data;
      reset({
        title: ev.title,
        description: ev.description,
        category_id: String(ev.category.id),
        venue_name: ev.venue_name,
        address: ev.address,
        city: ev.city,
        state: ev.state,
        country: ev.country,
        start_datetime: isoToLocalInput(ev.start_datetime),
        end_datetime: isoToLocalInput(ev.end_datetime),
        timezone: ev.timezone || 'Asia/Kolkata',
        banner_image_url: ev.banner_image_url?.startsWith('http') ? ev.banner_image_url : '',
      });
    }
  }, [isEdit, eventQuery.data, reset]);

  useEffect(() => {
    if (!bannerFile) {
      setBannerFilePreview(null);
      return;
    }
    const url = URL.createObjectURL(bannerFile);
    setBannerFilePreview(url);
    return () => URL.revokeObjectURL(url);
  }, [bannerFile]);

  const handleBannerFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    setBannerFileError(null);
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    if (!ACCEPTED_BANNER_TYPES.includes(file.type)) {
      setBannerFileError('Please choose a JPEG, PNG, or WebP image.');
      return;
    }
    if (file.size > MAX_BANNER_BYTES) {
      setBannerFileError('Image must be 5 MB or smaller.');
      return;
    }
    setBannerFile(file);
  };

  const mutation = useMutation({
    mutationFn: async (values: EventFormValues) => {
      const existingBannerUrl = eventQuery.data?.banner_image_url ?? null;
      const keepLocalBanner =
        isEdit && !bannerFile && !values.banner_image_url && existingBannerUrl?.startsWith('/api/');

      const basePayload = {
        title: values.title,
        description: values.description,
        category_id: Number(values.category_id),
        venue_name: values.venue_name,
        address: values.address,
        city: values.city,
        state: values.state,
        country: values.country,
        start_datetime: localInputToIsoWithOffset(values.start_datetime),
        end_datetime: localInputToIsoWithOffset(values.end_datetime),
        timezone: values.timezone,
      };

      // Don't accidentally wipe an existing locally uploaded banner when editing other fields.
      const payload =
        bannerFile || keepLocalBanner
          ? basePayload
          : {
              ...basePayload,
              banner_image_url: values.banner_image_url ? values.banner_image_url : null,
            };

      const saved = isEdit ? await updateEvent(id, payload) : await createEvent(payload);
      if (bannerFile) {
        return uploadEventBanner(saved.id, bannerFile);
      }
      return saved;
    },
    onMutate: () => ({ authSessionId: getAuthSessionId() }),
    onSuccess: (saved, _variables, context) => {
      if (context?.authSessionId !== getAuthSessionId()) return;
      queryClient.setQueryData(['event', saved.id], saved);
      queryClient.invalidateQueries({ queryKey: ['my-events'] });
      queryClient.invalidateQueries({ queryKey: ['event', saved.id] });
      queryClient.invalidateQueries({ queryKey: ['events'] });
      toast.success(isEdit ? 'Event updated.' : 'Draft event created!');
      navigate(`/organizer/events/${saved.id}`);
    },
    onError: (err) => toast.error(getErrorMessage(err, 'Could not save event.')),
  });

  const bannerUrl = watch('banner_image_url');
  const existingUploadedBanner =
    isEdit && eventQuery.data?.banner_image_url?.startsWith('/api/')
      ? eventQuery.data.banner_image_url
      : null;

  if (isEdit && eventQuery.isLoading) {
    return <PageLoader label="Loading event..." />;
  }

  if (isEdit && eventQuery.data && !['draft', 'rejected'].includes(eventQuery.data.status)) {
    return (
      <div className="max-w-2xl">
        <ErrorBanner
          message={`Only draft or rejected events can have details edited (currently "${eventQuery.data.status}"). You can still update the banner photo from the event page.`}
        />
        <Link
          to={`/organizer/events/${id}`}
          className="mt-4 inline-flex items-center gap-2 text-sm font-medium text-[#6D4AFF]"
        >
          <ArrowLeft className="h-4 w-4" /> Back to event
        </Link>
      </div>
    );
  }

  const previewSrc =
  bannerFilePreview ||
  (bannerUrl && /^https?:\/\/.+/.test(bannerUrl) ? bannerUrl : null) ||
  (existingUploadedBanner ? resolveBannerUrl(existingUploadedBanner) : null);

  return (
    <div className="max-w-3xl">
      <Link
        to={isEdit ? `/organizer/events/${id}` : '/organizer/events'}
        className="mb-4 inline-flex items-center gap-1.5 rounded-full border border-[#E6E2EE] bg-white px-3 py-1.5 text-xs font-medium text-[#5B546D] hover:border-[#D7CAFF] hover:text-[#161224]"
      >
        <ArrowLeft className="h-3.5 w-3.5" />
        Back
      </Link>

      <PageHeader
        title={isEdit ? 'Edit Event Draft' : 'Create New Event'}
        description={
          isEdit
            ? 'Revise your event details, then resubmit for admin approval.'
            : 'Events start as Draft. Submit for admin review when ready to go live.'
        }
      />

      <form onSubmit={handleSubmit((v) => mutation.mutate(v))} className="space-y-5" noValidate>
        <Card>
          <CardHeader title="Event Basics" description="Core title, category, and attendee overview." />
          <CardContent className="space-y-4">
            <Input
              label="Event title"
              required
              placeholder="Indie Music Night — Ahmedabad"
              error={errors.title?.message}
              {...register('title')}
            />
            <Select
              label="Category"
              required
              error={errors.category_id?.message}
              {...register('category_id')}
            >
              <option value="">Choose a category...</option>
              {(categoriesQuery.data ?? []).map((cat) => (
                <option key={cat.id} value={cat.id}>
                  {cat.name}
                </option>
              ))}
            </Select>
            <Textarea
              label="Description"
              required
              rows={4}
              placeholder="Describe the lineup, schedule, and what guests should expect..."
              error={errors.description?.message}
              {...register('description')}
            />
          </CardContent>
        </Card>

        <Card>
          <CardHeader title="Location & Schedule" description="Where and when your event takes place." />
          <CardContent className="space-y-4">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <Input
                label="Venue name"
                required
                placeholder="Riverfront Amphitheatre"
                error={errors.venue_name?.message}
                {...register('venue_name')}
              />
              <Input
                label="Street address"
                required
                placeholder="Sabarmati Riverfront West"
                error={errors.address?.message}
                {...register('address')}
              />
              <Input label="City" required placeholder="Ahmedabad" error={errors.city?.message} {...register('city')} />
              <Input label="State" required placeholder="Gujarat" error={errors.state?.message} {...register('state')} />
              <Input label="Country" required placeholder="India" error={errors.country?.message} {...register('country')} />
              <Select label="Timezone" required error={errors.timezone?.message} {...register('timezone')}>
                {COMMON_TIMEZONES.map((tz) => (
                  <option key={tz} value={tz}>
                    {tz}
                  </option>
                ))}
              </Select>
              <Input
                type="datetime-local"
                label="Start date & time"
                required
                error={errors.start_datetime?.message}
                {...register('start_datetime')}
              />
              <Input
                type="datetime-local"
                label="End date & time"
                required
                error={errors.end_datetime?.message}
                {...register('end_datetime')}
              />
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader
            title="Banner Photo"
            description="Upload a photo file (JPEG, PNG, WebP up to 5 MB) or paste an image URL."
          />
          <CardContent className="space-y-3.5">
            <input
              ref={fileInputRef}
              type="file"
              accept="image/jpeg,image/png,image/webp"
              className="hidden"
              onChange={handleBannerFileChange}
            />

            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => fileInputRef.current?.click()}
              >
                <Upload className="h-3.5 w-3.5 text-[#6D4AFF]" />
                {bannerFile ? 'Replace selected photo' : 'Upload photo from device'}
              </Button>
              {bannerFile && (
                <span className="inline-flex items-center gap-1.5 rounded-full bg-[#F1ECFF] px-3 py-1 text-xs font-medium text-[#5B38F5]">
                  <span className="max-w-[180px] truncate">{bannerFile.name}</span>
                  <button
                    type="button"
                    aria-label="Clear selected photo"
                    onClick={() => setBannerFile(null)}
                    className="rounded-full p-0.5 hover:bg-white/70"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              )}
            </div>

            {bannerFileError && (
              <p className="text-xs font-medium text-[#C93654]">{bannerFileError}</p>
            )}

            <Input
              label="Or banner image URL"
              type="url"
              placeholder="https://example.com/banner.jpg"
              hint={
                bannerFile
                  ? 'Selected photo file will be uploaded and used instead of this URL.'
                  : "Leave blank to use Eventora's refined lavender fallback artwork."
              }
              disabled={Boolean(bannerFile)}
              error={errors.banner_image_url?.message}
              {...register('banner_image_url')}
            />

            {previewSrc ? (
              <div className="relative aspect-[16/7] w-full overflow-hidden rounded-xl border border-[#E6E2EE] bg-[#F3F1F7]">
                <img src={previewSrc} alt="Banner preview" className="h-full w-full object-cover" />
              </div>
            ) : (
              <div className="flex items-center gap-2 rounded-xl border border-dashed border-[#D3CDE0] bg-[#FAF9FC] px-4 py-3 text-xs text-[#847C99]">
                <ImageIcon className="h-4 w-4" />
                Live banner preview appears here
              </div>
            )}
          </CardContent>
        </Card>

        <div className="flex flex-wrap items-center justify-end gap-3 pt-1">
          <Link to={isEdit ? `/organizer/events/${id}` : '/organizer/events'}>
            <Button variant="outline">Cancel</Button>
          </Link>
          <Button type="submit" loading={mutation.isPending}>
            {isEdit ? 'Save Changes' : 'Save Draft'}
          </Button>
        </div>
      </form>
    </div>
  );
}
