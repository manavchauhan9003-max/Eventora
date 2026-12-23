import { useState, type ReactNode } from 'react';
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom';
import {
  Activity,
  BarChart3,
  CalendarDays,
  CalendarPlus,
  CheckSquare,
  Compass,
  LayoutDashboard,
  LogOut,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  QrCode,
  RotateCcw,
  ShieldCheck,
  Ticket,
  FolderTree,
  User,
  Users,
  X,
} from 'lucide-react';
import { useAuth } from '@/features/auth/AuthContext';
import { BrandLogo } from './PublicLayout';
import { MobileBottomNav, type MobileTabItem } from './MobileBottomNav';
import { LogoutConfirmModal } from '@/components/shared/LogoutConfirmModal';
import { StatusBadge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { cn } from '@/lib/format';

interface NavItem {
  to: string;
  label: string;
  icon: ReactNode;
  end?: boolean;
}

const organizerNav: NavItem[] = [
  { to: '/organizer', label: 'Analytics', icon: <BarChart3 className="h-4.5 w-4.5 shrink-0" />, end: true },
  { to: '/organizer/events', label: 'My Events', icon: <CalendarDays className="h-4.5 w-4.5 shrink-0" />, end: true },
  { to: '/organizer/events/new', label: 'Create Event', icon: <CalendarPlus className="h-4.5 w-4.5 shrink-0" /> },
  { to: '/check-in', label: 'QR Check-in', icon: <QrCode className="h-4.5 w-4.5 shrink-0" /> },
];

const adminNav: NavItem[] = [
  { to: '/admin', label: 'Overview', icon: <LayoutDashboard className="h-4.5 w-4.5 shrink-0" />, end: true },
  { to: '/admin/events/pending', label: 'Approvals', icon: <CheckSquare className="h-4.5 w-4.5 shrink-0" /> },
  { to: '/admin/events', label: 'All Events', icon: <CalendarDays className="h-4.5 w-4.5 shrink-0" />, end: true },
  { to: '/admin/categories', label: 'Categories', icon: <FolderTree className="h-4.5 w-4.5 shrink-0" /> },
  { to: '/admin/refunds', label: 'Refunds', icon: <RotateCcw className="h-4.5 w-4.5 shrink-0" /> },
  { to: '/admin/tickets', label: 'Ticket Stats', icon: <Ticket className="h-4.5 w-4.5 shrink-0" /> },
  { to: '/admin/users', label: 'Users Overview', icon: <Users className="h-4.5 w-4.5 shrink-0" /> },
  { to: '/admin/roles', label: 'Role Management', icon: <ShieldCheck className="h-4.5 w-4.5 shrink-0" /> },
  { to: '/admin/system', label: 'System Health', icon: <Activity className="h-4.5 w-4.5 shrink-0" /> },
  { to: '/check-in', label: 'QR Check-in', icon: <QrCode className="h-4.5 w-4.5 shrink-0" /> },
];

export function DashboardLayout({ portal }: { portal: 'organizer' | 'admin' }) {
  const { user, logout } = useAuth();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [logoutModalOpen, setLogoutModalOpen] = useState(false);
  const navigate = useNavigate();

  const items = portal === 'admin' ? adminNav : organizerNav;
  const portalLabel = portal === 'admin' ? 'Admin Portal' : 'Organizer Hub';

  const handleConfirmLogout = async () => {
    await logout();
    setLogoutModalOpen(false);
    setSidebarOpen(false);
    navigate('/login');
  };

  const mobileTabs: MobileTabItem[] =
    portal === 'admin'
      ? [
          { to: '/admin', label: 'Home', icon: <LayoutDashboard className="h-4.5 w-4.5" />, end: true },
          { to: '/admin/events/pending', label: 'Approvals', icon: <CheckSquare className="h-4.5 w-4.5" /> },
          { to: '/check-in', label: 'Scan', icon: <QrCode className="h-4.5 w-4.5" /> },
          { label: 'More', icon: <Menu className="h-4.5 w-4.5" />, onClick: () => setSidebarOpen(true) },
        ]
      : [
          { to: '/organizer', label: 'Home', icon: <BarChart3 className="h-4.5 w-4.5" />, end: true },
          { to: '/organizer/events', label: 'Events', icon: <CalendarDays className="h-4.5 w-4.5" />, end: true },
          { to: '/organizer/events/new', label: 'Create', icon: <CalendarPlus className="h-4.5 w-4.5" /> },
          { to: '/check-in', label: 'Scan', icon: <QrCode className="h-4.5 w-4.5" /> },
        ];

  const renderSidebarContent = (isDesktop: boolean) => {
    const mini = isDesktop && collapsed;
    return (
      <div className="flex h-full flex-col">
        <div
          className={cn(
            'flex h-15 items-center border-b border-[#F1EEF6] px-4',
            mini ? 'justify-center' : 'justify-between',
          )}
        >
          <BrandLogo collapsed={mini} />
          {!isDesktop && (
            <button
              type="button"
              onClick={() => setSidebarOpen(false)}
              className="rounded-xl p-1.5 text-[#847C99] hover:bg-[#F3F1F7] hover:text-[#161224]"
              aria-label="Close sidebar"
            >
              <X className="h-5 w-5" />
            </button>
          )}
        </div>

        {!mini && (
          <div className="px-4 pt-4">
            <p className="px-2.5 text-[10px] font-bold uppercase tracking-widest text-[#847C99]">
              {portalLabel}
            </p>
          </div>
        )}

        <nav className="subtle-scroll flex-1 space-y-1 overflow-y-auto px-3 py-3" aria-label={portalLabel}>
          {items.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              title={mini ? item.label : undefined}
              onClick={() => setSidebarOpen(false)}
              className={({ isActive }) =>
                cn(
                  'flex items-center gap-3 rounded-xl px-3 py-2.5 text-[13px] font-medium transition-all duration-150',
                  mini && 'justify-center px-0',
                  isActive
                    ? 'bg-[#F1ECFF] text-[#5B38F5] shadow-[inset_0_0_0_1px_#D7CAFF]'
                    : 'text-[#5B546D] hover:bg-[#F3F1F7] hover:text-[#161224]',
                )
              }
            >
              {item.icon}
              {!mini && <span className="truncate">{item.label}</span>}
            </NavLink>
          ))}

          <div className="my-3 border-t border-[#F1EEF6]" />
          <Link
            to="/events"
            title={mini ? 'Public Catalog' : undefined}
            onClick={() => setSidebarOpen(false)}
            className={cn(
              'flex items-center gap-3 rounded-xl px-3 py-2.5 text-[13px] font-medium text-[#5B546D] transition-colors hover:bg-[#F3F1F7] hover:text-[#161224]',
              mini && 'justify-center px-0',
            )}
          >
            <Compass className="h-4.5 w-4.5 shrink-0" />
            {!mini && <span>Public Catalog</span>}
          </Link>
          <Link
            to="/profile"
            title={mini ? 'Profile' : undefined}
            onClick={() => setSidebarOpen(false)}
            className={cn(
              'flex items-center gap-3 rounded-xl px-3 py-2.5 text-[13px] font-medium text-[#5B546D] transition-colors hover:bg-[#F3F1F7] hover:text-[#161224]',
              mini && 'justify-center px-0',
            )}
          >
            <User className="h-4.5 w-4.5 shrink-0" />
            {!mini && <span>Profile</span>}
          </Link>
        </nav>

        <div className="border-t border-[#F1EEF6] p-3">
          {isDesktop && (
            <button
              type="button"
              onClick={() => setCollapsed((v) => !v)}
              className={cn(
                'mb-2 flex w-full items-center gap-2 rounded-xl px-3 py-2 text-xs font-medium text-[#847C99] transition-colors hover:bg-[#F3F1F7] hover:text-[#161224]',
                mini && 'justify-center px-0',
              )}
              aria-label={mini ? 'Expand sidebar' : 'Collapse sidebar'}
            >
              {mini ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
              {!mini && <span>Collapse</span>}
            </button>
          )}

          {user && !mini && (
            <div className="mb-3 flex items-center gap-2.5 rounded-xl bg-[#FAF9FC] p-2.5 border border-[#F1EEF6]">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#F1ECFF] text-xs font-bold text-[#6D4AFF]">
                {user.full_name.charAt(0).toUpperCase()}
              </span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-xs font-semibold text-[#161224]">{user.full_name}</p>
                <StatusBadge status={user.role} className="mt-0.5 text-[10px] px-2 py-0" />
              </div>
            </div>
          )}

          <Button
            variant="outline"
            size="sm"
            fullWidth
            onClick={() => setLogoutModalOpen(true)}
            aria-label="Sign out"
            title={mini ? 'Sign out' : undefined}
          >
            <LogOut className="h-4 w-4 shrink-0" />
            {!mini && <span>Sign out</span>}
          </Button>
        </div>
      </div>
    );
  };

  return (
    <div className="flex min-h-dvh bg-[#FAF9FC]">
      {/* Desktop collapsible sidebar */}
      <aside
        className={cn(
          'hidden shrink-0 border-r border-[#E6E2EE] bg-white transition-[width] duration-200 lg:fixed lg:inset-y-0 lg:block',
          collapsed ? 'lg:w-[76px]' : 'lg:w-64',
        )}
      >
        {renderSidebarContent(true)}
      </aside>

      {/* Mobile / tablet slide-over drawer */}
      {sidebarOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="animate-fade-in fixed inset-0 bg-[#161224]/40 backdrop-blur-[3px]"
            onClick={() => setSidebarOpen(false)}
          />
          <aside className="pb-safe relative z-10 flex w-72 max-w-[84vw] flex-col bg-white shadow-[0_24px_64px_rgba(22,18,36,0.2)]">
            {renderSidebarContent(false)}
          </aside>
        </div>
      )}

      {/* Main area */}
      <div
        className={cn(
          'flex min-w-0 flex-1 flex-col transition-[padding] duration-200',
          collapsed ? 'lg:pl-[76px]' : 'lg:pl-64',
        )}
      >
        {/* Mobile & tablet frosted command header */}
        <header className="glass-chrome landscape-compact-header pt-safe sticky top-0 z-30 flex h-14 items-center justify-between border-b border-[#E6E2EE]/80 px-4 lg:hidden">
          <div className="flex items-center gap-2.5 min-w-0">
            <button
              type="button"
              onClick={() => setSidebarOpen(true)}
              className="rounded-xl p-1.5 text-[#5B546D] hover:bg-[#F3F1F7] hover:text-[#161224]"
              aria-label="Open menu"
            >
              <Menu className="h-5 w-5" />
            </button>
            <span className="truncate font-display text-sm font-bold text-[#161224]">
              {portalLabel}
            </span>
          </div>
          {user && <StatusBadge status={user.role} />}
        </header>

        <main className="mx-auto w-full max-w-[1360px] flex-1 min-w-0 px-4 pb-24 pt-5 sm:px-6 sm:pt-6 lg:px-8 lg:pb-10 lg:pt-8">
          <Outlet />
        </main>

        {/* Adaptive bottom tab bar on mobile / tablet */}
        <MobileBottomNav
          items={mobileTabs}
          className="lg:hidden"
          ariaLabel={`${portalLabel} navigation`}
        />
      </div>

      <LogoutConfirmModal
        open={logoutModalOpen}
        onClose={() => setLogoutModalOpen(false)}
        onConfirm={handleConfirmLogout}
        userEmail={user?.email}
      />
    </div>
  );
}
