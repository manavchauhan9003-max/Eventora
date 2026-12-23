import axios, { AxiosError, type InternalAxiosRequestConfig } from 'axios';
import type { TokenResponse } from '@/types/api';

const BASE_URL = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, '') || '';
export const API_V1_BASE_URL = `${BASE_URL}/api/v1`;
const REFRESH_TOKEN_KEY = 'eventora_refresh_token';

// Access token lives ONLY in memory (never written to localStorage/sessionStorage).
let accessToken: string | null = null;
let refreshPromise: Promise<TokenResponse | null> | null = null;
let onSessionExpired: (() => void) | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function getAccessToken(): string | null {
  return accessToken;
}

export function getStoredRefreshToken(): string | null {
  try {
    return sessionStorage.getItem(REFRESH_TOKEN_KEY);
  } catch {
    return null;
  }
}

export function storeTokens(tokens: TokenResponse): void {
  accessToken = tokens.access_token;
  try {
    sessionStorage.setItem(REFRESH_TOKEN_KEY, tokens.refresh_token);
  } catch {
    // Ignore storage quota/privacy mode errors
  }
}

export function clearTokens(): void {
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

  if (!refreshPromise) {
    refreshPromise = refreshClient
      .post<TokenResponse>('/auth/refresh', { refresh_token: refreshToken })
      .then((res) => {
        storeTokens(res.data);
        return res.data;
      })
      .catch(() => {
        clearTokens();
        return null;
      })
      .finally(() => {
        refreshPromise = null;
      });
  }

  return refreshPromise;
}

api.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  if (accessToken && !config.headers.Authorization) {
    config.headers.Authorization = `Bearer ${accessToken}`;
  }
  return config;
});

interface RetryableRequest extends InternalAxiosRequestConfig {
  _retried?: boolean;
}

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
      url.includes('/auth/google/exchange');

    if (status === 401 && original && !original._retried && !isAuthRoute && getStoredRefreshToken()) {
      original._retried = true;
      const newTokens = await refreshSession();
      if (newTokens) {
        original.headers.Authorization = `Bearer ${newTokens.access_token}`;
        return api(original);
      }
      onSessionExpired?.();
    }

    return Promise.reject(error);
  },
);
