import { Navigate, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { ShieldAlert } from 'lucide-react';
import { useAuth } from '@/features/auth/AuthContext';
import { PageLoader } from '@/components/ui/Feedback';
import { Button } from '@/components/ui/Button';
import { getHomePathForRole } from '@/lib/format';
import type { UserRole } from '@/types/api';

export function ProtectedRoute({ allowedRoles }: { allowedRoles?: UserRole[] }) {
  const { user, isLoading, isAuthenticated } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();

  if (isLoading) {
    return <PageLoader label="Restoring your session..." />;
  }

  if (!isAuthenticated || !user) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  if (allowedRoles && !allowedRoles.includes(user.role)) {
    const fallback = getHomePathForRole(user.role);
    return (
      <div className="ambient-lavender flex min-h-[70vh] flex-col items-center justify-center p-6 text-center">
        <div className="bento-card flex max-w-md flex-col items-center p-8">
          <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-[#FFFBEB] text-[#B46A08]">
            <ShieldAlert className="h-7 w-7" />
          </div>
          <h1 className="mt-4 font-display text-xl font-bold text-[#161224]">
            Access restricted
          </h1>
          <p className="mt-1.5 text-sm text-[#5B546D]">
            Your account role (<strong className="capitalize text-[#161224]">{user.role}</strong>)
            does not have permission to view this area.
          </p>
          <Button className="mt-5" onClick={() => navigate(fallback)}>
            Go to your dashboard
          </Button>
        </div>
      </div>
    );
  }

  return <Outlet />;
}
