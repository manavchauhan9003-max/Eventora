import axios, { AxiosError, type InternalAxiosRequestConfig } from 'axios';
import type { TokenResponse } from '@/types/api';

const BASE_URL = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, '') || '';
export const API_V1_BASE_URL = `${BASE_URL}/api/v1`;
const REFRESH_TOKEN_KEY = 'eventora_refresh_token';

// Access token lives ONLY in memory (never written to localStorage/sessionStorage).
let accessToken: string | null = null;
let sessionEpoch = 0;
// Advances on session boundaries (logout, new login/exchange start, or direct storeTokens),
// not on same-session token rotation during refreshSession().
let authSessionId = 0;
let expiredAtEpoch: number | null = null;
let activeRefresh: { authSessionId: number; promise: Promise<TokenResponse | null> } | null = null;
let onSessionExpired: (() => void) | null = null;

function writeTokens(tokens: TokenResponse): void {
  sessionEpoch += 1;
  accessToken = tokens.access_token;
  try {
    sessionStorage.setItem(REFRESH_TOKEN_KEY, tokens.refresh_token);
  } catch {
    // Ignore storage quota/privacy mode errors
  }
}

export function getAccessToken(): string | null {
  return accessToken;
}

export function getAuthSessionId(): number {
  return authSessionId;
}

export function getStoredRefreshToken(): string | null {
  try {
    return sessionStorage.getItem(REFRESH_TOKEN_KEY);
  } catch {
    return null;
  }
}

export function beginAuthAttempt(): number {
  sessionEpoch += 1;
  authSessionId += 1;
  return sessionEpoch;
}

export function storeTokens(tokens: TokenResponse): void {
  authSessionId += 1;
  writeTokens(tokens);
}

export function storeTokensIfCurrent(tokens: TokenResponse, expectedEpoch: number): boolean {
  if (sessionEpoch !== expectedEpoch) {
    return false;
  }
  writeTokens(tokens);
  return true;
}

export function clearTokens(): void {
  sessionEpoch += 1;
  authSessionId += 1;
  accessToken = null;
  try {
    sessionStorage.removeItem(REFRESH_TOKEN_KEY);
  } catch {
    // Ignore
  }
}

export function registerSessionExpiredHandler(handler: () => void): void {
  onSessionExpired = handler;
}

export const api = axios.create({
  baseURL: API_V1_BASE_URL,
  // Allow enough headroom if Redis is down on Windows while backend circuit-breaker trips.
  timeout: 35_000,
});

// Separate bare client for refresh so interceptors never recurse.
const refreshClient = axios.create({
  baseURL: API_V1_BASE_URL,
  timeout: 35_000,
});

/** Single-flight refresh: concurrent 401s share one refresh request to respect token rotation. */
export async function refreshSession(): Promise<TokenResponse | null> {
  const refreshToken = getStoredRefreshToken();
  if (!refreshToken) return null;

  const currentSessionId = authSessionId;
  if (!activeRefresh || activeRefresh.authSessionId !== currentSessionId) {
    const startEpoch = sessionEpoch;
    expiredAtEpoch = null;
    const promise = refreshClient
      .post<TokenResponse>('/auth/refresh', { refresh_token: refreshToken })
      .then((res) => {
        // Guard against logout or a newer login completing while refresh was in flight.
        if (!storeTokensIfCurrent(res.data, startEpoch)) {
          return null;
        }
        return res.data;
      })
      .catch(() => {
        if (sessionEpoch === startEpoch) {
          clearTokens();
          expiredAtEpoch = sessionEpoch;
        }
        return null;
      })
      .finally(() => {
        if (activeRefresh?.promise === promise) {
          activeRefresh = null;
        }
      });
    activeRefresh = { authSessionId: currentSessionId, promise };
  }

  return activeRefresh.promise;
}

interface RetryableRequest extends InternalAxiosRequestConfig {
  _retried?: boolean;
  _authSessionId?: number;
}

api.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  const retryable = config as RetryableRequest;
  retryable._authSessionId = authSessionId;
  if (accessToken && !config.headers.Authorization) {
    config.headers.Authorization = `Bearer ${accessToken}`;
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const original = error.config as RetryableRequest | undefined;
    const status = error.response?.status;
    const url = original?.url || '';

    const isAuthRoute =
      url.includes('/auth/login') ||
      url.includes('/auth/register') ||
      url.includes('/auth/refresh') ||
      url.includes('/auth/logout') ||
      url.includes('/auth/google/exchange');

    const isSameSession =
      original?._authSessionId !== undefined && original._authSessionId === authSessionId;

    if (
      status === 401 &&
      original &&
      !original._retried &&
      !isAuthRoute &&
      isSameSession &&
      getStoredRefreshToken()
    ) {
      original._retried = true;
      const newTokens = await refreshSession();
      if (newTokens) {
        if (original._authSessionId !== authSessionId || accessToken !== newTokens.access_token) {
          return Promise.reject(error);
        }
        original.headers.Authorization = `Bearer ${newTokens.access_token}`;
        return api(original);
      }
      // Only expire when this refresh actually failed and cleared the session;
      // intentional logout or a newer auth attempt advances sessionEpoch without setting expiredAtEpoch.
      if (expiredAtEpoch !== null && sessionEpoch === expiredAtEpoch && !accessToken && !getStoredRefreshToken()) {
        expiredAtEpoch = null;
        onSessionExpired?.();
      }
    }

    return Promise.reject(error);
  },
);
