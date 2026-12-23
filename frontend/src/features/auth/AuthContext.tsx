import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import * as authApi from '@/api/auth';
import { getStoredRefreshToken, refreshSession, registerSessionExpiredHandler } from '@/api/client';
import type { RegisterRequest, UserRead } from '@/types/api';

interface AuthContextValue {
  user: UserRead | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  login: (email: string, password: string) => Promise<UserRead>;
  register: (payload: RegisterRequest) => Promise<UserRead>;
  logout: () => Promise<void>;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

// Module-level promise prevents React 19 <StrictMode> double-mount from rotating the refresh token twice.
let initialRestorePromise: Promise<UserRead | null> | null = null;

function restoreSessionOnce(): Promise<UserRead | null> {
  if (!getStoredRefreshToken()) {
    return Promise.resolve(null);
  }
  if (!initialRestorePromise) {
    initialRestorePromise = refreshSession()
      .then(async (tokens) => {
        if (!tokens) return null;
        try {
          return await authApi.fetchMe();
        } catch {
          return null;
        }
      })
      .finally(() => {
        // Clear after microtask window so later full-page flows can re-run if needed
        setTimeout(() => {
          initialRestorePromise = null;
        }, 0);
      });
  }
  return initialRestorePromise;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserRead | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  const clearAuth = useCallback(() => {
    setUser(null);
  }, []);

  useEffect(() => {
    registerSessionExpiredHandler(clearAuth);
  }, [clearAuth]);

  useEffect(() => {
    let active = true;
    restoreSessionOnce().then((restoredUser) => {
      if (!active) return;
      setUser(restoredUser);
      setIsLoading(false);
    });
    return () => {
      active = false;
    };
  }, []);

  const login = useCallback(async (email: string, password: string): Promise<UserRead> => {
    await authApi.login(email, password);
    const me = await authApi.fetchMe();
    setUser(me);
    return me;
  }, []);

  const register = useCallback(async (payload: RegisterRequest): Promise<UserRead> => {
    return authApi.register(payload);
  }, []);

  const logout = useCallback(async (): Promise<void> => {
    await authApi.logout();
    setUser(null);
  }, []);

  const refreshUser = useCallback(async (): Promise<void> => {
    const me = await authApi.fetchMe();
    setUser(me);
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      isLoading,
      isAuthenticated: Boolean(user),
      login,
      register,
      logout,
      refreshUser,
    }),
    [user, isLoading, login, register, logout, refreshUser],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>');
  return ctx;
}
