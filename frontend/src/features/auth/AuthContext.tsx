import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import * as authApi from '@/api/auth';
import { getStoredRefreshToken, refreshSession, registerSessionExpiredHandler } from '@/api/client';
import type { RegisterRequest, UserRead } from '@/types/api';

interface AuthContextValue {
  user: UserRead | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  login: (email: string, password: string) => Promise<UserRead>;
  loginWithGoogleCode: (code: string) => Promise<UserRead>;
  register: (payload: RegisterRequest) => Promise<UserRead>;
  logout: () => Promise<void>;
  refreshUser: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

// Module-level promise prevents React 19 <StrictMode> double-mount from rotating the refresh token twice.
let initialRestorePromise: Promise<UserRead | null> | null = null;
// Module-level single-flight guard prevents React 19 <StrictMode> double-mount from redeeming a one-time OAuth code twice.
let activeGoogleExchange: { code: string; promise: Promise<UserRead> } | null = null;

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
  const authEpochRef = useRef(0);

  const clearAuth = useCallback(() => {
    authEpochRef.current += 1;
    setUser(null);
  }, []);

  useEffect(() => {
    registerSessionExpiredHandler(clearAuth);
  }, [clearAuth]);

  useEffect(() => {
    if (activeGoogleExchange) {
      return;
    }
    let active = true;
    const startEpoch = authEpochRef.current;
    restoreSessionOnce().then((restoredUser) => {
      if (!active || authEpochRef.current !== startEpoch) return;
      setUser(restoredUser);
      setIsLoading(false);
    });
    return () => {
      active = false;
    };
  }, []);

  const login = useCallback(async (email: string, password: string): Promise<UserRead> => {
    authEpochRef.current += 1;
    await authApi.login(email, password);
    const me = await authApi.fetchMe();
    setUser(me);
    setIsLoading(false);
    return me;
  }, []);

  const loginWithGoogleCode = useCallback(async (code: string): Promise<UserRead> => {
    authEpochRef.current += 1;
    if (!activeGoogleExchange || activeGoogleExchange.code !== code) {
      const pendingRestore = initialRestorePromise;
      const promise = (async () => {
        // Wait for any in-flight startup session refresh so old tokens cannot overwrite the new Google session.
        if (pendingRestore) {
          await pendingRestore;
        }
        await authApi.exchangeGoogleCode(code);
        return authApi.fetchMe();
      })();
      activeGoogleExchange = { code, promise };
      promise.finally(() => {
        setTimeout(() => {
          if (activeGoogleExchange?.promise === promise) {
            activeGoogleExchange = null;
          }
        }, 0);
      });
    }

    try {
      const me = await activeGoogleExchange.promise;
      authEpochRef.current += 1;
      setUser(me);
      return me;
    } finally {
      setIsLoading(false);
    }
  }, []);

  const register = useCallback(async (payload: RegisterRequest): Promise<UserRead> => {
    return authApi.register(payload);
  }, []);

  const logout = useCallback(async (): Promise<void> => {
    authEpochRef.current += 1;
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
      loginWithGoogleCode,
      register,
      logout,
      refreshUser,
    }),
    [user, isLoading, login, loginWithGoogleCode, register, logout, refreshUser],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>');
  return ctx;
}
