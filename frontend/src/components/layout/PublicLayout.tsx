import { useState } from 'react';
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom';
import {
  CalendarDays,
  LayoutDashboard,
  LogIn,
  LogOut,
  QrCode,
  Ticket,
  User,
} from 'lucide-react';
import { useAuth } from '@/features/auth/AuthContext';
import { BrandLogo, EventoraIcon } from '@/components/ui/BrandLogo';
import { Button } from '@/components/ui/Button';
import { StatusBadge } from '@/components/ui/Badge';
import { LogoutConfirmModal } from '@/components/shared/LogoutConfirmModal';
import { MobileBottomNav, type MobileTabItem } from './MobileBottomNav';
import { cn, getHomePathForRole } from '@/lib/format';

export { BrandLogo };

export function PublicLayout() {
  const { user, isAuthenticated, logout } = useAuth();
  const [logoutModalOpen, setLogoutModalOpen] = useState(false);
  const navigate = useNavigate();

  const handleConfirmLogout = async () => {
    await logout();
    setLogoutModalOpen(false);
    navigate('/events');
  };

  const navLinkClass = ({ isActive }: { isActive: boolean }) =>
    cn(
      'rounded-full px-3.5 py-1.5 text-[13px] font-medium transition-all duration-150',
      isActive
        ? 'bg-[#F1ECFF] text-[#5B38F5]'
        : 'text-[#5B546D] hover:bg-[#F3F1F7] hover:text-[#161224]',
    );

  // Adaptive bottom tab items for mobile (< md)
  const mobileTabs: MobileTabItem[] = (() => {
    if (user?.role === 'customer') {
      return [
        { to: '/events', label: 'Explore', icon: <CalendarDays className="h-4.5 w-4.5" /> },
        { to: '/my/bookings', label: 'Bookings', icon: <Ticket className="h-4.5 w-4.5" /> },
        { to: '/my/tickets', label: 'Tickets', icon: <QrCode className="h-4.5 w-4.5" /> },
        { to: '/profile', label: 'Profile', icon: <User className="h-4.5 w-4.5" /> },
      ];
    }
    if (user?.role === 'organizer' || user?.role === 'admin') {
      return [
        { to: '/events', label: 'Explore', icon: <CalendarDays className="h-4.5 w-4.5" /> },
        {
          to: getHomePathForRole(user.role),
          label: 'Dashboard',
          icon: <LayoutDashboard className="h-4.5 w-4.5" />,
        },
        { to: '/check-in', label: 'Check-in', icon: <QrCode className="h-4.5 w-4.5" /> },
        { to: '/profile', label: 'Profile', icon: <User className="h-4.5 w-4.5" /> },
      ];
    }
    return [
      { to: '/events', label: 'Explore', icon: <CalendarDays className="h-4.5 w-4.5" /> },
      { to: '/login', label: 'Sign in', icon: <LogIn className="h-4.5 w-4.5" /> },
      { to: '/register', label: 'Join', icon: <User className="h-4.5 w-4.5" /> },
    ];
  })();

  return (
    <div className="flex min-h-dvh flex-col bg-[#FAF9FC]">
      <header className="glass-chrome landscape-compact-header pt-safe sticky top-0 z-40 border-b border-[#E6E2EE]/80">
        <div className="mx-auto flex h-15 max-w-7xl items-center justify-between gap-3 px-4 sm:px-6 lg:px-8">
          <div className="flex items-center gap-6 lg:gap-8 min-w-0">
            <BrandLogo />
            <nav className="hidden items-center gap-1 md:flex" aria-label="Main navigation">
              <NavLink to="/events" className={navLinkClass}>
                Explore
              </NavLink>
              {user?.role === 'customer' && (
                <>
                  <NavLink to="/my/bookings" className={navLinkClass}>
                    My Bookings
                  </NavLink>
                  <NavLink to="/my/tickets" className={navLinkClass}>
                    My Tickets
                  </NavLink>
                </>
              )}
              {user?.role === 'organizer' && (
                <>
                  <NavLink to="/organizer" className={navLinkClass}>
                    Organizer Hub
                  </NavLink>
                  <NavLink to="/check-in" className={navLinkClass}>
                    Check-in
                  </NavLink>
                </>
              )}
              {user?.role === 'admin' && (
                <>
                  <NavLink to="/admin" className={navLinkClass}>
                    Admin Portal
                  </NavLink>
                  <NavLink to="/check-in" className={navLinkClass}>
                    Check-in
                  </NavLink>
                </>
              )}
            </nav>
          </div>

          {/* Desktop actions */}
          <div className="hidden items-center gap-2.5 md:flex shrink-0">
            {isAuthenticated && user ? (
              <>
                <Link
                  to="/profile"
                  className="flex items-center gap-2 rounded-full border border-[#E6E2EE] bg-white py-1 pl-1.5 pr-2.5 text-[13px] font-medium text-[#161224] shadow-[0_1px_2px_rgba(22,18,36,0.03)] transition-colors hover:border-[#D7CAFF] hover:bg-[#FAF9FC]"
                >
                  <span className="flex h-6.5 w-6.5 items-center justify-center rounded-full bg-[#F1ECFF] text-xs font-bold text-[#6D4AFF]">
                    {user.full_name.charAt(0).toUpperCase()}
                  </span>
                  <span className="max-w-[130px] truncate">{user.full_name}</span>
                  <StatusBadge status={user.role} />
                </Link>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setLogoutModalOpen(true)}
                  aria-label="Sign out"
                  title="Sign out"
                >
                  <LogOut className="h-4 w-4" />
                </Button>
              </>
            ) : (
              <>
                <Link to="/login">
                  <Button variant="ghost" size="sm">
                    Sign in
                  </Button>
                </Link>
                <Link to="/register">
                  <Button size="sm">Get started</Button>
                </Link>
              </>
            )}
          </div>

          {/* Mobile compact right control */}
          <div className="flex items-center gap-2 md:hidden shrink-0">
            {isAuthenticated && user ? (
              <>
                <Link
                  to="/profile"
                  className="flex h-8 w-8 items-center justify-center rounded-full border border-[#E6E2EE] bg-[#F1ECFF] text-xs font-bold text-[#6D4AFF]"
                  aria-label="Profile"
                >
                  {user.full_name.charAt(0).toUpperCase()}
                </Link>
                <button
                  type="button"
                  onClick={() => setLogoutModalOpen(true)}
                  aria-label="Sign out"
                  className="flex h-8 w-8 items-center justify-center rounded-full text-[#5B546D] hover:bg-[#F3F1F7]"
                >
                  <LogOut className="h-4 w-4" />
                </button>
              </>
            ) : (
              <Link to="/register">
                <Button size="sm">Join</Button>
              </Link>
            )}
          </div>
        </div>
      </header>

      <main className="flex-1 min-w-0 pb-20 md:pb-0">
        <Outlet />
      </main>

      <footer className="hidden border-t border-[#E6E2EE] bg-white md:block">
        <div className="mx-auto flex max-w-7xl flex-col items-center justify-between gap-3 px-6 py-6 text-xs text-[#847C99] sm:flex-row lg:px-8">
          <div className="flex items-center gap-2">
            <EventoraIcon size={22} variant="light" />
            <span className="font-display text-sm font-extrabold tracking-[-0.04em] text-[#1E0B3C] lowercase">
              eventora
            </span>
            <span>· Modern Event Booking &amp; Management</span>
          </div>
          <p>Secured by FastAPI · Razorpay Test Mode · Signed QR Passes</p>
        </div>
      </footer>

      {/* Mobile native-like bottom tab bar */}
      <MobileBottomNav items={mobileTabs} className="md:hidden" />

      <LogoutConfirmModal
        open={logoutModalOpen}
        onClose={() => setLogoutModalOpen(false)}
        onConfirm={handleConfirmLogout}
        userEmail={user?.email}
      />
    </div>
  );
}
