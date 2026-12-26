import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import * as authApi from '@/api/auth';
import { getStoredRefreshToken, refreshSession, registerSessionExpiredHandler } from '@/api/client';
import type { AuthUserRead, RegisterRequest, UserRead } from '@/types/api';

interface AuthContextValue {
  user: AuthUserRead | null;
  isLoading: boolean;
  isAuthenticated: boolean;
  login: (email: string, password: string) => Promise<AuthUserRead>;
  loginWithGoogleCode: (code: string) => Promise<AuthUserRead>;
  register: (payload: RegisterRequest) => Promise<UserRead>;
  logout: () => Promise<void>;
  refreshUser: () => Promise<void>;
  setPassword: (password: string) => Promise<void>;
}

const SESSION_CHANGED_ERROR = 'Authentication session changed. Please try again.';

const AuthContext = createContext<AuthContextValue | null>(null);

// Module-level promise prevents React 19 <StrictMode> double-mount from rotating the refresh token twice.
let initialRestorePromise: Promise<AuthUserRead | null> | null = null;

// Module-level single-flight guard prevents React 19 <StrictMode> double-mount from redeeming a one-time OAuth code twice.
let activeGoogleExchange: { code: string; promise: Promise<AuthUserRead>; cancelled: boolean } | null = null;

function cancelActiveGoogleExchange(): void {
  if (activeGoogleExchange) {
    activeGoogleExchange.cancelled = true;
    activeGoogleExchange = null;
  }
}

function restoreSessionOnce(): Promise<AuthUserRead | null> {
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
  const queryClient = useQueryClient();
  const [user, setUser] = useState<AuthUserRead | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const authEpochRef = useRef(0);

  const clearAuth = useCallback(() => {
    authEpochRef.current += 1;
    setUser(null);
    queryClient.clear();
  }, [queryClient]);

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

  const login = useCallback(async (email: string, password: string): Promise<AuthUserRead> => {
    cancelActiveGoogleExchange();

    const startEpoch = (authEpochRef.current += 1);
    const tokens = await authApi.login(email, password);

    if (!tokens || authEpochRef.current !== startEpoch) {
      throw new Error(SESSION_CHANGED_ERROR);
    }

    const me = await authApi.fetchMe();

    if (authEpochRef.current !== startEpoch) {
      throw new Error(SESSION_CHANGED_ERROR);
    }

    queryClient.clear();
    setUser(me);
    setIsLoading(false);

    return me;
  }, [queryClient]);

  const loginWithGoogleCode = useCallback(async (code: string): Promise<AuthUserRead> => {
    const startEpoch = (authEpochRef.current += 1);

    if (!activeGoogleExchange || activeGoogleExchange.code !== code || activeGoogleExchange.cancelled) {
      cancelActiveGoogleExchange();

      const pendingRestore = initialRestorePromise;

      const exchange: { code: string; promise: Promise<AuthUserRead>; cancelled: boolean } = {
        code,
        promise: Promise.resolve(null as unknown as AuthUserRead),
        cancelled: false,
      };

      const promise = (async () => {
        // Wait for any in-flight startup session refresh so old tokens cannot overwrite the new Google session.
        if (pendingRestore) {
          await pendingRestore;
        }

        if (exchange.cancelled) {
          throw new Error(SESSION_CHANGED_ERROR);
        }

        const tokens = await authApi.exchangeGoogleCode(code);

        if (!tokens || exchange.cancelled) {
          throw new Error(SESSION_CHANGED_ERROR);
        }

        return authApi.fetchMe();
      })();

      exchange.promise = promise;
      activeGoogleExchange = exchange;

      const clearActiveExchange = () => {
        setTimeout(() => {
          if (activeGoogleExchange?.promise === promise) {
            activeGoogleExchange = null;
          }
        }, 0);
      };

      promise.then(clearActiveExchange, clearActiveExchange);
    }

    try {
      const me = await activeGoogleExchange.promise;

      if (authEpochRef.current !== startEpoch) {
        throw new Error(SESSION_CHANGED_ERROR);
      }

      queryClient.clear();
      setUser(me);

      return me;
    } finally {
      if (authEpochRef.current === startEpoch) {
        setIsLoading(false);
      }
    }
  }, [queryClient]);

  const register = useCallback(async (payload: RegisterRequest): Promise<UserRead> => {
    return authApi.register(payload);
  }, []);

  const logout = useCallback(async (): Promise<void> => {
    cancelActiveGoogleExchange();

    authEpochRef.current += 1;
    setUser(null);
    queryClient.clear();

    await authApi.logout();
  }, [queryClient]);

  const refreshUser = useCallback(async (): Promise<void> => {
    const startEpoch = authEpochRef.current;
    const me = await authApi.fetchMe();

    if (authEpochRef.current === startEpoch) {
      setUser(me);
    }
  }, []);

  const setPassword = useCallback(async (password: string): Promise<void> => {
    const startEpoch = authEpochRef.current;

    await authApi.setPassword(password);

    if (authEpochRef.current !== startEpoch) {
      throw new Error(SESSION_CHANGED_ERROR);
    }

    const me = await authApi.fetchMe();

    if (authEpochRef.current !== startEpoch) {
      throw new Error(SESSION_CHANGED_ERROR);
    }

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
      setPassword,
    }),
    [user, isLoading, login, loginWithGoogleCode, register, logout, refreshUser, setPassword],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);

  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>');

  return ctx;
}
