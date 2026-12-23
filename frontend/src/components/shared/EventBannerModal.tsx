import { useEffect, useRef, useState, type ChangeEvent, type DragEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { ImagePlus, Link2, Trash2, Upload } from 'lucide-react';
import { getAuthSessionId } from '@/api/client';
import { updateEventBannerUrl, uploadEventBanner } from '@/api/events';
import { EventBannerFallback } from '@/components/shared/EventCard';
import { Button } from '@/components/ui/Button';
import { Input } from '@/components/ui/FormControls';
import { Modal } from '@/components/ui/Modal';
import { cn } from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';
import type { EventRead } from '@/types/api';

const MAX_BYTES = 5 * 1024 * 1024;
const ACCEPTED_TYPES = ['image/jpeg', 'image/png', 'image/webp'];

type BannerTab = 'upload' | 'url';

export function EventBannerModal({
  open,
  onClose,
  event,
}: {
  open: boolean;
  onClose: () => void;
  event: EventRead;
}) {
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [tab, setTab] = useState<BannerTab>('upload');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [filePreviewUrl, setFilePreviewUrl] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);

  const [urlInput, setUrlInput] = useState(
    event.banner_image_url?.startsWith('http') ? event.banner_image_url : '',
  );
  const [urlFailed, setUrlFailed] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setTab('upload');
    setSelectedFile(null);
    setLocalError(null);
    setDragging(false);
    setUrlInput(event.banner_image_url?.startsWith('http') ? event.banner_image_url : '');
    setUrlFailed(false);
  }, [open, event.banner_image_url]);

  useEffect(() => {
    if (!selectedFile) {
      setFilePreviewUrl(null);
      return;
    }
    const url = URL.createObjectURL(selectedFile);
    setFilePreviewUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [selectedFile]);

  const invalidate = (updated: EventRead) => {
    queryClient.setQueryData(['event', updated.id], updated);
    queryClient.invalidateQueries({ queryKey: ['event', updated.id] });
    queryClient.invalidateQueries({ queryKey: ['my-events'] });
    queryClient.invalidateQueries({ queryKey: ['events'] });
  };

  const uploadMutation = useMutation({
    mutationFn: () => {
      if (!selectedFile) throw new Error('Select a photo first');
      return uploadEventBanner(event.id, selectedFile);
    },
    onMutate: () => ({ authSessionId: getAuthSessionId() }),
    onSuccess: (updated, _variables, context) => {
      if (context?.authSessionId !== getAuthSessionId()) return;
      invalidate(updated);
      toast.success('Event banner uploaded!');
      onClose();
    },
    onError: (err) => toast.error(getErrorMessage(err, 'Could not upload banner image.')),
  });

  const urlMutation = useMutation({
    mutationFn: () => {
      const trimmed = urlInput.trim();
      if (!/^https?:\/\/.+/.test(trimmed)) {
        throw new Error('Enter a valid http:// or https:// image URL');
      }
      return updateEventBannerUrl(event.id, trimmed);
    },
    onMutate: () => ({ authSessionId: getAuthSessionId() }),
    onSuccess: (updated, _variables, context) => {
      if (context?.authSessionId !== getAuthSessionId()) return;
      invalidate(updated);
      toast.success('Event banner updated!');
      onClose();
    },
    onError: (err) => toast.error(getErrorMessage(err, 'Could not update banner URL.')),
  });

  const removeMutation = useMutation({
    mutationFn: () => updateEventBannerUrl(event.id, null),
    onMutate: () => ({ authSessionId: getAuthSessionId() }),
    onSuccess: (updated, _variables, context) => {
      if (context?.authSessionId !== getAuthSessionId()) return;
      invalidate(updated);
      toast.success('Event banner removed.');
      onClose();
    },
    onError: (err) => toast.error(getErrorMessage(err, 'Could not remove banner.')),
  });

  const busy = uploadMutation.isPending || urlMutation.isPending || removeMutation.isPending;

  const acceptFile = (file: File | undefined | null) => {
    setLocalError(null);
    if (!file) return;
    if (!ACCEPTED_TYPES.includes(file.type)) {
      setLocalError('Please choose a JPEG, PNG, or WebP image.');
      return;
    }
    if (file.size > MAX_BYTES) {
      setLocalError('Image must be 5 MB or smaller.');
      return;
    }
    setSelectedFile(file);
  };

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    acceptFile(e.target.files?.[0]);
    e.target.value = '';
  };

  const handleDrop = (e: DragEvent<HTMLButtonElement>) => {
    e.preventDefault();
    setDragging(false);
    acceptFile(e.dataTransfer.files?.[0]);
  };

  const trimmedUrl = urlInput.trim();
  const validHttpUrl = /^https?:\/\/.+/.test(trimmedUrl);

  return (
    <Modal
      open={open}
      onClose={() => !busy && onClose()}
      title={event.banner_image_url ? 'Change Event Banner' : 'Add Event Banner'}
      description="Upload a photo from your device or paste an image link. Changes appear live immediately."
      size="md"
      footer={
        <div className="flex w-full flex-wrap items-center gap-2">
          {event.banner_image_url && (
            <Button
              variant="ghost"
              size="sm"
              className="mr-auto text-[#C93654] hover:bg-[#FFF1F3] hover:text-[#B02845]"
              loading={removeMutation.isPending}
              disabled={busy && !removeMutation.isPending}
              onClick={() => removeMutation.mutate()}
            >
              <Trash2 className="h-3.5 w-3.5" />
              Remove
            </Button>
          )}
          <div className={cn('flex items-center gap-2', !event.banner_image_url && 'ml-auto')}>
            <Button variant="outline" disabled={busy} onClick={onClose}>
              Cancel
            </Button>
            {tab === 'upload' ? (
              <Button
                disabled={!selectedFile || (busy && !uploadMutation.isPending)}
                loading={uploadMutation.isPending}
                onClick={() => uploadMutation.mutate()}
              >
                <Upload className="h-4 w-4" />
                Upload &amp; Save
              </Button>
            ) : (
              <Button
                disabled={!validHttpUrl || (busy && !urlMutation.isPending)}
                loading={urlMutation.isPending}
                onClick={() => urlMutation.mutate()}
              >
                Save URL
              </Button>
            )}
          </div>
        </div>
      }
    >
      <div className="space-y-4">
        {/* Segmented tabs */}
        <div className="grid grid-cols-2 gap-1.5 rounded-xl border border-[#E6E2EE] bg-[#FAF9FC] p-1">
          <button
            type="button"
            onClick={() => {
              setTab('upload');
              setLocalError(null);
            }}
            className={cn(
              'flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition-all',
              tab === 'upload'
                ? 'bg-white text-[#5B38F5] shadow-xs'
                : 'text-[#5B546D] hover:text-[#161224]',
            )}
          >
            <ImagePlus className="h-3.5 w-3.5" />
            Upload Photo
          </button>
          <button
            type="button"
            onClick={() => {
              setTab('url');
              setLocalError(null);
            }}
            className={cn(
              'flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-semibold transition-all',
              tab === 'url'
                ? 'bg-white text-[#5B38F5] shadow-xs'
                : 'text-[#5B546D] hover:text-[#161224]',
            )}
          >
            <Link2 className="h-3.5 w-3.5" />
            Image URL
          </button>
        </div>

        {tab === 'upload' ? (
          <div className="space-y-3">
            <input
              ref={fileInputRef}
              type="file"
              accept="image/jpeg,image/png,image/webp"
              className="hidden"
              onChange={handleFileChange}
            />

            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={handleDrop}
              className={cn(
                'flex w-full flex-col items-center justify-center gap-2 rounded-2xl border-2 border-dashed p-5 text-center transition-colors',
                dragging
                  ? 'border-[#6D4AFF] bg-[#F1ECFF]'
                  : 'border-[#D3CDE0] bg-[#FAF9FC] hover:border-[#9375FF] hover:bg-[#F6F3FF]',
              )}
            >
              <span className="flex h-11 w-11 items-center justify-center rounded-2xl bg-[#F1ECFF] text-[#6D4AFF]">
                <Upload className="h-5 w-5" />
              </span>
              <div className="space-y-0.5">
                <p className="text-sm font-semibold text-[#161224]">
                  {selectedFile ? selectedFile.name : 'Tap or drop a banner photo here'}
                </p>
                <p className="text-xs text-[#847C99]">
                  JPEG, PNG, or WebP · Max 5 MB · Recommended 16:9
                </p>
              </div>
            </button>

            {localError && (
              <p className="rounded-xl border border-[#F9C6D0] bg-[#FFF1F3] px-3 py-2 text-xs font-medium text-[#991F38]">
                {localError}
              </p>
            )}

            <div className="relative aspect-[16/9] w-full overflow-hidden rounded-xl border border-[#E6E2EE] bg-[#F3F1F7]">
              {filePreviewUrl ? (
                <img
                  src={filePreviewUrl}
                  alt="Selected banner preview"
                  className="h-full w-full object-cover"
                />
              ) : (
                <EventBannerFallback title={event.title} category={event.category.name} />
              )}
            </div>
          </div>
        ) : (
          <div className="space-y-3">
            <Input
              label="Public image URL"
              type="url"
              placeholder="https://images.unsplash.com/..."
              hint="Use a direct http:// or https:// link to a JPEG, PNG, or WebP image."
              value={urlInput}
              onChange={(e) => {
                setUrlInput(e.target.value);
                setUrlFailed(false);
              }}
            />

            <div className="relative aspect-[16/9] w-full overflow-hidden rounded-xl border border-[#E6E2EE] bg-[#F3F1F7]">
              {validHttpUrl && !urlFailed ? (
                <img
                  src={trimmedUrl}
                  alt="Banner URL preview"
                  className="h-full w-full object-cover"
                  onError={() => setUrlFailed(true)}
                />
              ) : (
                <EventBannerFallback title={event.title} category={event.category.name} />
              )}
            </div>

            {validHttpUrl && urlFailed && (
              <p className="text-xs font-medium text-[#925406]">
                Preview could not load from this URL. Try uploading the photo file instead.
              </p>
            )}
          </div>
        )}
      </div>
    </Modal>
  );
}
