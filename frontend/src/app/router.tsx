import { lazy, Suspense, type ReactNode } from 'react';
import { createBrowserRouter, Navigate } from 'react-router-dom';
import { PublicLayout } from '@/components/layout/PublicLayout';
import { DashboardLayout } from '@/components/layout/DashboardLayout';
import { PageLoader } from '@/components/ui/Feedback';
import { ProtectedRoute } from './ProtectedRoute';
import { useAuth } from '@/features/auth/AuthContext';
import { ForgotPasswordPage } from '@/pages/auth/ForgotPasswordPage';
import { ResetPasswordPage } from '@/pages/auth/ResetPasswordPage';

// Keep public entry pages eager for instant first paint; lazy-load heavy dashboards & scanner.
import { LoginPage } from '@/pages/auth/LoginPage';
import { RegisterPage } from '@/pages/auth/RegisterPage';
import { GoogleCallbackPage } from '@/pages/auth/GoogleCallbackPage';
import { SetPasswordPage } from '@/pages/auth/SetPasswordPage';
import { EventsCatalogPage } from '@/pages/events/EventsCatalogPage';
import { EventDetailPage } from '@/pages/events/EventDetailPage';
import { NotFoundPage } from '@/pages/NotFoundPage';

const ProfilePage = lazy(() =>
  import('@/pages/ProfilePage').then((m) => ({ default: m.ProfilePage })),
);
const MyBookingsPage = lazy(() =>
  import('@/pages/customer/MyBookingsPage').then((m) => ({ default: m.MyBookingsPage })),
);
const BookingDetailPage = lazy(() =>
  import('@/pages/customer/BookingDetailPage').then((m) => ({ default: m.BookingDetailPage })),
);
const MyTicketsPage = lazy(() =>
  import('@/pages/customer/MyTicketsPage').then((m) => ({ default: m.MyTicketsPage })),
);

const OrganizerAnalyticsPage = lazy(() =>
  import('@/pages/organizer/OrganizerAnalyticsPage').then((m) => ({
    default: m.OrganizerAnalyticsPage,
  })),
);
const OrganizerEventsPage = lazy(() =>
  import('@/pages/organizer/OrganizerEventsPage').then((m) => ({
    default: m.OrganizerEventsPage,
  })),
);
const EventFormPage = lazy(() =>
  import('@/pages/organizer/EventFormPage').then((m) => ({ default: m.EventFormPage })),
);
const OrganizerEventDetailPage = lazy(() =>
  import('@/pages/organizer/OrganizerEventDetailPage').then((m) => ({
    default: m.OrganizerEventDetailPage,
  })),
);

const CheckInScannerPage = lazy(() =>
  import('@/pages/checkin/CheckInScannerPage').then((m) => ({ default: m.CheckInScannerPage })),
);

const AdminOverviewPage = lazy(() =>
  import('@/pages/admin/AdminOverviewPage').then((m) => ({ default: m.AdminOverviewPage })),
);
const AdminEventsPage = lazy(() =>
  import('@/pages/admin/AdminEventsPage').then((m) => ({ default: m.AdminEventsPage })),
);
const AdminCategoriesPage = lazy(() =>
  import('@/pages/admin/AdminCategoriesPage').then((m) => ({ default: m.AdminCategoriesPage })),
);
const AdminRefundsPage = lazy(() =>
  import('@/pages/admin/AdminRefundsPage').then((m) => ({ default: m.AdminRefundsPage })),
);
const AdminTicketsPage = lazy(() =>
  import('@/pages/admin/AdminTicketsPage').then((m) => ({ default: m.AdminTicketsPage })),
);
const AdminUsersPage = lazy(() =>
  import('@/pages/admin/AdminUsersPage').then((m) => ({ default: m.AdminUsersPage })),
);
const AdminRolesPage = lazy(() =>
  import('@/pages/admin/AdminRolesPage').then((m) => ({ default: m.AdminRolesPage })),
);
const AdminSystemStatusPage = lazy(() =>
  import('@/pages/admin/AdminSystemStatusPage').then((m) => ({
    default: m.AdminSystemStatusPage,
  })),
);

function withSuspense(node: ReactNode) {
  return <Suspense fallback={<PageLoader label="Loading page..." />}>{node}</Suspense>;
}

function StaffDashboardShell() {
  const { user } = useAuth();
  return <DashboardLayout portal={user?.role === 'admin' ? 'admin' : 'organizer'} />;
}

export const router = createBrowserRouter([
  { path: '/login', element: <LoginPage /> },
  { path: '/register', element: <RegisterPage /> },
  { path: '/forgot-password', element: <ForgotPasswordPage /> },
  { path: '/reset-password', element: <ResetPasswordPage /> },
  { path: '/auth/google/callback', element: <GoogleCallbackPage /> },

  // Password setup is available only to authenticated users without a local password.
  {
    element: <ProtectedRoute />,
    children: [{ path: '/set-password', element: <SetPasswordPage /> }],
  },

  // Public + Customer routes
  {
    element: <PublicLayout />,
    children: [
      { path: '/', element: <Navigate to="/events" replace /> },
      { path: '/events', element: <EventsCatalogPage /> },
      { path: '/events/:eventId', element: <EventDetailPage /> },

      // Any authenticated user
      {
        element: <ProtectedRoute />,
        children: [{ path: '/profile', element: withSuspense(<ProfilePage />) }],
      },

      // Customer-only routes (mirrors backend CustomerUser guard strictly)
      {
        element: <ProtectedRoute allowedRoles={['customer']} />,
        children: [
          { path: '/my/bookings', element: withSuspense(<MyBookingsPage />) },
          { path: '/my/bookings/:bookingId', element: withSuspense(<BookingDetailPage />) },
          { path: '/my/tickets', element: withSuspense(<MyTicketsPage />) },
        ],
      },

      { path: '*', element: <NotFoundPage /> },
    ],
  },

  // Organizer-only portal
  {
    element: <ProtectedRoute allowedRoles={['organizer']} />,
    children: [
      {
        element: <DashboardLayout portal="organizer" />,
        children: [
          { path: '/organizer', element: withSuspense(<OrganizerAnalyticsPage />) },
          { path: '/organizer/events', element: withSuspense(<OrganizerEventsPage />) },
          { path: '/organizer/events/new', element: withSuspense(<EventFormPage />) },
          { path: '/organizer/events/:eventId', element: withSuspense(<OrganizerEventDetailPage />) },
          { path: '/organizer/events/:eventId/edit', element: withSuspense(<EventFormPage />) },
        ],
      },
    ],
  },

  // Shared staff QR Check-in route (organizer OR admin)
  {
    element: <ProtectedRoute allowedRoles={['organizer', 'admin']} />,
    children: [
      {
        element: <StaffDashboardShell />,
        children: [{ path: '/check-in', element: withSuspense(<CheckInScannerPage />) }],
      },
    ],
  },

  // Admin-only portal
  {
    element: <ProtectedRoute allowedRoles={['admin']} />,
    children: [
      {
        element: <DashboardLayout portal="admin" />,
        children: [
          { path: '/admin', element: withSuspense(<AdminOverviewPage />) },
          { path: '/admin/events/pending', element: withSuspense(<AdminEventsPage mode="pending" />) },
          { path: '/admin/events', element: withSuspense(<AdminEventsPage mode="all" />) },
          { path: '/admin/categories', element: withSuspense(<AdminCategoriesPage />) },
          { path: '/admin/refunds', element: withSuspense(<AdminRefundsPage />) },
          { path: '/admin/tickets', element: withSuspense(<AdminTicketsPage />) },
          { path: '/admin/users', element: withSuspense(<AdminUsersPage />) },
          { path: '/admin/roles', element: withSuspense(<AdminRolesPage />) },
          { path: '/admin/system', element: withSuspense(<AdminSystemStatusPage />) },
        ],
      },
    ],
  },
]);