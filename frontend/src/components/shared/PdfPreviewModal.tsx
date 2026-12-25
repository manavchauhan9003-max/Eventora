import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { Download, Loader2, ShieldCheck } from 'lucide-react';
import { Modal } from '@/components/ui/Modal';
import { Button } from '@/components/ui/Button';
import { ErrorBanner } from '@/components/ui/Feedback';
import { triggerBlobDownload } from '@/lib/format';
import { getErrorMessage } from '@/lib/errors';

export function PdfPreviewModal({
  open,
  onClose,
  title,
  filename,
  loadPdf,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  filename: string;
  loadPdf: () => Promise<Blob>;
}) {
  const [blob, setBlob] = useState<Blob | null>(null);
  const [objectUrl, setObjectUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirmingDownload, setConfirmingDownload] = useState(false);

  useEffect(() => {
    if (!open) {
      setConfirmingDownload(false);
      return;
    }
    let active = true;
    let url: string | null = null;

    setLoading(true);
    setError(null);
    setBlob(null);
    setObjectUrl(null);
    setConfirmingDownload(false);

    loadPdf()
      .then((pdfBlob) => {
        if (!active) return;
        url = URL.createObjectURL(pdfBlob);
        setBlob(pdfBlob);
        setObjectUrl(url);
      })
      .catch((err) => {
        if (!active) return;
        setError(getErrorMessage(err, 'Could not load ticket PDF.'));
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [open, loadPdf]);

  const handleConfirmDownload = () => {
    if (!blob) return;
    triggerBlobDownload(blob, filename);
    setConfirmingDownload(false);
    toast.success(`Downloaded ${filename}.`);
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      description="Preview your signed PDF pass below. Confirm before saving it to your device."
      size="xl"
      footer={
        confirmingDownload ? (
          <div className="flex w-full min-w-0 flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <p className="min-w-0 text-xs font-medium text-[#161224] break-all">
              Download <span className="font-mono text-[#5B38F5]">{filename}</span> to your device?
            </p>
            <div className="flex w-full shrink-0 items-center justify-end gap-2 sm:w-auto">
              <Button variant="outline" size="sm" onClick={() => setConfirmingDownload(false)}>
                Cancel
              </Button>
              <Button size="sm" disabled={!blob} onClick={handleConfirmDownload}>
                <Download className="h-4 w-4" />
                Confirm Download
              </Button>
            </div>
          </div>
        ) : (
          <>
            <div className="mr-auto hidden items-center gap-1.5 text-[11px] text-[#847C99] sm:flex">
              <ShieldCheck className="h-3.5 w-3.5 text-[#0F8A5F]" />
              <span>HMAC-signed PDF pass</span>
            </div>
            <Button variant="outline" onClick={onClose}>
              Close
            </Button>
            <Button disabled={!blob} onClick={() => setConfirmingDownload(true)}>
              <Download className="h-4 w-4" />
              Download PDF
            </Button>
          </>
        )
      }
    >
      {loading && (
        <div className="flex h-[52dvh] flex-col items-center justify-center gap-3 text-[#5B546D]">
          <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-[#F1ECFF]">
            <Loader2 className="h-6 w-6 animate-spin text-[#6D4AFF]" />
          </div>
          <p className="text-sm font-medium">Generating secure QR ticket PDF...</p>
        </div>
      )}
      {error && <ErrorBanner message={error} />}
      {objectUrl && !loading && (
        <div className="w-full max-w-full overflow-hidden rounded-xl border border-[#E6E2EE] bg-[#F3F1F7]">
          <object
            data={objectUrl}
            type="application/pdf"
            className="block h-[58dvh] w-full max-w-full sm:h-[64dvh]"
          >
            <div className="flex h-full min-h-[50dvh] flex-col items-center justify-center gap-4 rounded-xl border border-dashed border-[#D3CDE0] bg-[#FAF9FC] p-5 text-center text-sm text-[#5B546D]">
              <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-[#F1ECFF]">
                <ShieldCheck className="h-7 w-7 text-[#6D4AFF]" />
              </div>

              <div className="space-y-1">
                <p className="font-semibold text-[#161224]">
                  Your ticket PDF is ready
                </p>
                <p>
                  This browser cannot display PDFs inline. Open your ticket in a PDF viewer or download it.
                </p>
              </div>

              <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row">
                <Button
                  variant="outline"
                  disabled={!blob}
                  onClick={handleConfirmDownload}
                >
                  <Download className="h-4 w-4" />
                  Save Ticket
                </Button>

                <Button
                  disabled={!blob}
                  onClick={() => setConfirmingDownload(true)}
                >
                  <Download className="h-4 w-4" />
                  Download PDF
                </Button>
              </div>
            </div>
          </object>
        </div>
      )}
    </Modal>
  );
}
