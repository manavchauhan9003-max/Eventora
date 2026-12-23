import { useState } from 'react';
import { LogOut } from 'lucide-react';
import { Modal } from '@/components/ui/Modal';
import { Button } from '@/components/ui/Button';

export function LogoutConfirmModal({
  open,
  onClose,
  onConfirm,
  userEmail,
}: {
  open: boolean;
  onClose: () => void;
  onConfirm: () => Promise<void>;
  userEmail?: string;
}) {
  const [submitting, setSubmitting] = useState(false);

  const handleClose = () => {
    if (submitting) return;
    onClose();
  };

  const handleConfirm = async () => {
    setSubmitting(true);
    try {
      await onConfirm();
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={handleClose}
      title="Sign out of eventora?"
      description="You will need to sign back in to access your bookings, passes, or dashboard."
      size="sm"
      footer={
        <>
          <Button variant="outline" disabled={submitting} onClick={handleClose}>
            Cancel
          </Button>
          <Button variant="danger" loading={submitting} onClick={handleConfirm}>
            <LogOut className="h-4 w-4" />
            Yes, sign out
          </Button>
        </>
      }
    >
      <div className="flex items-start gap-3 rounded-xl border border-[#E6E2EE] bg-[#FAF9FC] p-3.5 text-sm text-[#5B546D]">
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#FFF1F3] text-[#C93654]">
          <LogOut className="h-4 w-4" />
        </div>
        <div className="min-w-0">
          <p className="font-medium text-[#161224]">Confirm sign out</p>
          <p className="mt-0.5 text-xs text-[#5B546D] break-all">
            {userEmail
              ? `Signing out from ${userEmail}. Any active session on this device will end.`
              : 'Your active session on this device will end.'}
          </p>
        </div>
      </div>
    </Modal>
  );
}
