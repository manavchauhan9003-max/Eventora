import { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Html5Qrcode } from 'html5-qrcode';
import { toast } from 'sonner';
import {
  AlertTriangle,
  Camera,
  CameraOff,
  CheckCircle2,
  Keyboard,
  QrCode,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { listMyEvents } from '@/api/events';
import { listAdminEvents } from '@/api/admin';
import { checkInTicketQr, validateTicketQr } from '@/api/tickets';
import { useAuth } from '@/features/auth/AuthContext';
import { BentoGrid, BentoTile } from '@/components/ui/BentoGrid';
import { StatusBadge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Card, CardContent, CardHeader } from '@/components/ui/Card';
import { Input, Select } from '@/components/ui/FormControls';
import { PageHeader } from '@/components/ui/Feedback';
import { parseApiError } from '@/lib/errors';
import { cn, formatDateTime } from '@/lib/format';
import type { TicketScanRead } from '@/types/api';

interface ScanAttempt {
  id: number;
  time: string;
  mode: 'validate' | 'check-in';
  ok: boolean;
  code: string;
  message: string;
  ticket?: TicketScanRead;
}

export function CheckInScannerPage() {
  const { user } = useAuth();
  const [searchParams] = useSearchParams();
  const [pinnedEventId, setPinnedEventId] = useState(searchParams.get('event_id') || '');
  const [mode, setMode] = useState<'check-in' | 'validate'>('check-in');
  const [manualToken, setManualToken] = useState('');
  const [busy, setBusy] = useState(false);
  const [cameraActive, setCameraActive] = useState(false);
  const [cameraStarting, setCameraStarting] = useState(false);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [latestResult, setLatestResult] = useState<ScanAttempt | null>(null);
  const [history, setHistory] = useState<ScanAttempt[]>([]);

  const scannerRef = useRef<Html5Qrcode | null>(null);
  const lastDecodedRef = useRef<{ token: string; ts: number }>({ token: '', ts: 0 });
  const busyRef = useRef(false);
  const startingRef = useRef(false);
  const mountedRef = useRef(true);

  const isAdmin = user?.role === 'admin';
  const eventsQuery = useQuery({
    queryKey: ['scanner-events', user?.role],
    queryFn: async () => {
      if (isAdmin) {
        const res = await listAdminEvents({ page: 1, page_size: 100 });
        return res.items;
      }
      const res = await listMyEvents({ page: 1, page_size: 100 });
      return res.items;
    },
  });

  const processToken = useCallback(
    async (rawToken: string) => {
      const token = rawToken.trim();
      if (!token || busyRef.current) return;

      busyRef.current = true;
      setBusy(true);
      const event_id = pinnedEventId ? Number(pinnedEventId) : undefined;

      try {
        const result =
          mode === 'validate'
            ? await validateTicketQr({ qr_token: token, event_id })
            : await checkInTicketQr({ qr_token: token, event_id });

        const attempt: ScanAttempt = {
          id: Date.now(),
          time: new Date().toISOString(),
          mode,
          ok: true,
          code: result.result,
          message:
            result.result === 'checked_in'
              ? `Admitted: ${result.ticket_code} (${result.ticket_type_name})`
              : `Valid ticket: ${result.ticket_code} — ready for admission`,
          ticket: result,
        };
        setLatestResult(attempt);
        setHistory((prev) => [attempt, ...prev].slice(0, 25));
        toast.success(attempt.message);
        setManualToken('');
      } catch (err) {
        const parsed = parseApiError(err, 'Scan rejected.');
        const attempt: ScanAttempt = {
          id: Date.now(),
          time: new Date().toISOString(),
          mode,
          ok: false,
          code: parsed.code || 'invalid',
          message: parsed.message,
        };
        setLatestResult(attempt);
        setHistory((prev) => [attempt, ...prev].slice(0, 25));
        toast.error(parsed.message);
      } finally {
        busyRef.current = false;
        setBusy(false);
      }
    },
    [mode, pinnedEventId],
  );

  const stopCamera = useCallback(async () => {
    const instance = scannerRef.current;
    scannerRef.current = null;
    try {
      if (instance?.isScanning) {
        await instance.stop();
      }
      instance?.clear();
    } catch {
      // ignore stop/clear errors during teardown
    } finally {
      if (mountedRef.current) {
        setCameraActive(false);
      }
    }
  }, []);

  const startCamera = async () => {
    if (startingRef.current) return;
    startingRef.current = true;
    setCameraStarting(true);
    setCameraError(null);
    await stopCamera();

    const onDecode = (decodedText: string) => {
      const now = Date.now();
      if (lastDecodedRef.current.token === decodedText && now - lastDecodedRef.current.ts < 3000) {
        return;
      }
      lastDecodedRef.current = { token: decodedText, ts: now };
      processToken(decodedText);
    };

    try {
      const qr = new Html5Qrcode('eventora-qr-reader');
      scannerRef.current = qr;
      const config = { fps: 10, qrbox: { width: 220, height: 220 } };

      try {
        await qr.start({ facingMode: 'environment' }, config, onDecode, () => {});
      } catch {
        // Fallback for laptops/desktops where rear "environment" facingMode is unavailable
        const cameras = await Html5Qrcode.getCameras();
        if (!cameras || cameras.length === 0) {
          throw new Error('No camera found on this device. Use manual token entry instead.');
        }
        await qr.start(cameras[0].id, config, onDecode, () => {});
      }

      if (!mountedRef.current) {
        await stopCamera();
        return;
      }
      setCameraActive(true);
    } catch (err) {
      await stopCamera();
      if (mountedRef.current) {
        setCameraError(
          err instanceof Error
            ? err.message
            : 'Could not access camera. Check permissions or use manual entry.',
        );
      }
    } finally {
      startingRef.current = false;
      if (mountedRef.current) {
        setCameraStarting(false);
      }
    }
  };

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      stopCamera();
    };
  }, [stopCamera]);

  const resultStyles = latestResult
    ? latestResult.ok
      ? 'border-[#8FD1B8] bg-[#ECFDF5] text-[#0B6646]'
      : latestResult.code === 'already_checked_in' || latestResult.code === 'event_mismatch'
        ? 'border-[#FDE6A8] bg-[#FFFBEB] text-[#925406]'
        : 'border-[#F9C6D0] bg-[#FFF1F3] text-[#991F38]'
    : '';

  return (
    <div className="max-w-5xl">
      <PageHeader
        title="QR Check-in"
        description="Fast gate admission with atomic duplicate protection. Works in portrait and landscape."
      />

      {/* Event Pin & Mode Segmented Control */}
      <Card className="mb-5 p-4 sm:p-5">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Select
            label="Pin to event (recommended)"
            value={pinnedEventId}
            onChange={(e) => setPinnedEventId(e.target.value)}
            hint="Rejects valid passes from any other event."
          >
            <option value="">Any authorized event</option>
            {(eventsQuery.data ?? []).map((ev) => (
              <option key={ev.id} value={ev.id}>
                {ev.title} ({ev.status})
              </option>
            ))}
          </Select>

          <div>
            <p className="mb-1.5 text-xs font-semibold text-[#3C354D]">Scan Mode</p>
            <div className="grid grid-cols-2 gap-1 rounded-xl border border-[#E6E2EE] bg-[#FAF9FC] p-1">
              <button
                type="button"
                onClick={() => setMode('check-in')}
                className={cn(
                  'flex h-8.5 items-center justify-center gap-1.5 rounded-lg text-xs font-semibold transition-all duration-150',
                  mode === 'check-in'
                    ? 'bg-[#6D4AFF] text-white shadow-xs'
                    : 'text-[#5B546D] hover:text-[#161224]',
                )}
              >
                <QrCode className="h-3.5 w-3.5" />
                Admit
              </button>
              <button
                type="button"
                onClick={() => setMode('validate')}
                className={cn(
                  'flex h-8.5 items-center justify-center gap-1.5 rounded-lg text-xs font-semibold transition-all duration-150',
                  mode === 'validate'
                    ? 'bg-[#0F8A5F] text-white shadow-xs'
                    : 'text-[#5B546D] hover:text-[#161224]',
                )}
              >
                <ShieldCheck className="h-3.5 w-3.5" />
                Preview Only
              </button>
            </div>
            <p className="mt-1.5 text-xs text-[#847C99]">
              {mode === 'check-in'
                ? 'Marks the pass as checked in immediately.'
                : 'Read-only check — does not consume the pass.'}
            </p>
          </div>
        </div>
      </Card>

      {/* Instant Full-Width Status Banner */}
      {latestResult && (
        <div
          className={cn('mb-5 flex items-start gap-3 rounded-2xl border-2 p-4 sm:p-5 shadow-xs', resultStyles)}
          role="status"
          aria-live="polite"
        >
          {latestResult.ok ? (
            <CheckCircle2 className="mt-0.5 h-6 w-6 shrink-0 text-[#0F8A5F]" />
          ) : latestResult.code === 'already_checked_in' || latestResult.code === 'event_mismatch' ? (
            <AlertTriangle className="mt-0.5 h-6 w-6 shrink-0 text-[#B46A08]" />
          ) : (
            <XCircle className="mt-0.5 h-6 w-6 shrink-0 text-[#C93654]" />
          )}
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <p className="font-display text-base font-extrabold sm:text-lg">
                {latestResult.ok
                  ? latestResult.mode === 'check-in'
                    ? 'ENTRY APPROVED'
                    : 'PASS VALID'
                  : 'ENTRY DENIED'}
              </p>
              <StatusBadge status={latestResult.code} />
            </div>
            <p className="mt-1 text-sm font-medium">{latestResult.message}</p>
            {latestResult.ticket && (
              <p className="mt-1 text-xs opacity-80">
                {latestResult.ticket.event_title} · {latestResult.ticket.ticket_type_name}
                {latestResult.ticket.checked_in_at
                  ? ` · Checked in ${formatDateTime(latestResult.ticket.checked_in_at)}`
                  : ''}
              </p>
            )}
          </div>
        </div>
      )}

      {/* Adaptive Grid: portrait stacked, landscape/tablet/desktop 2-column split */}
      <BentoGrid className="sm:grid-cols-2 lg:grid-cols-12">
        <BentoTile span={6} className="overflow-hidden">
          <CardHeader
            title="Camera Scanner"
            description="Point camera at the guest's QR code."
            action={
              cameraActive ? (
                <Button variant="outline" size="sm" onClick={stopCamera}>
                  <CameraOff className="h-4 w-4" />
                  Stop
                </Button>
              ) : (
                <Button size="sm" loading={cameraStarting} onClick={startCamera}>
                  <Camera className="h-4 w-4" />
                  Start
                </Button>
              )
            }
          />
          <CardContent>
            {/* Wrapper holds React placeholder as a SIBLING of #eventora-qr-reader so
                html5-qrcode can mutate #eventora-qr-reader without breaking React's removeChild. */}
            <div className="relative min-h-[240px] w-full overflow-hidden rounded-2xl bg-[#F3F1F7]">
              <div id="eventora-qr-reader" className="w-full" />
              {!cameraActive && (
                <div className="absolute inset-0 flex items-center justify-center rounded-2xl border border-dashed border-[#D3CDE0] bg-[#F3F1F7] p-6 text-center text-sm text-[#5B546D]">
                  <div>
                    <span className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-[#F1ECFF] text-[#6D4AFF]">
                      <Camera className="h-6 w-6" />
                    </span>
                    {cameraStarting ? (
                      <span>Requesting camera access...</span>
                    ) : (
                      <span>
                        Tap <strong>Start</strong> to activate the gate camera.
                      </span>
                    )}
                  </div>
                </div>
              )}
            </div>
            {cameraError && (
              <p className="mt-3 rounded-xl border border-[#FDE6A8] bg-[#FFFBEB] px-3 py-2 text-xs text-[#925406]">
                {cameraError}
              </p>
            )}
          </CardContent>
        </BentoTile>

        <div className="space-y-5 lg:col-span-6 min-w-0">
          <Card>
            <CardHeader
              title="Manual Token Entry"
              description="USB scanner or pasted QR token payload."
              action={<Keyboard className="h-4 w-4 text-[#847C99]" />}
            />
            <CardContent>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  processToken(manualToken);
                }}
                className="space-y-3"
              >
                <Input
                  label="QR Token"
                  placeholder="EVT1...."
                  value={manualToken}
                  onChange={(e) => setManualToken(e.target.value)}
                  autoComplete="off"
                />
                <Button type="submit" fullWidth loading={busy} disabled={!manualToken.trim()}>
                  {mode === 'check-in' ? 'Verify & Admit Pass' : 'Validate Pass'}
                </Button>
              </form>
            </CardContent>
          </Card>

          <Card>
            <CardHeader
              title="Session Scan Feed"
              description={`${history.length} recent attempts`}
            />
            <CardContent className="subtle-scroll max-h-60 space-y-2 overflow-y-auto">
              {history.length === 0 ? (
                <p className="text-sm text-[#847C99]">
                  Scan outcomes will stream here in real time.
                </p>
              ) : (
                history.map((item) => (
                  <div
                    key={item.id}
                    className="flex items-start justify-between gap-3 rounded-xl border border-[#F1EEF6] bg-[#FAF9FC] px-3 py-2.5 text-xs"
                  >
                    <div className="min-w-0">
                      <p className="truncate font-semibold text-[#161224]">{item.message}</p>
                      <p className="mt-0.5 text-[#847C99]">
                        {formatDateTime(item.time)} · {item.mode}
                      </p>
                    </div>
                    <StatusBadge status={item.code} />
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </div>
      </BentoGrid>
    </div>
  );
}
