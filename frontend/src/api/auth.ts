import {
  API_V1_BASE_URL,
  api,
  beginAuthAttempt,
  clearTokens,
  getStoredRefreshToken,
  storeTokensIfCurrent,
} from './client';
import type {
  AuthUserRead,
  RegisterRequest,
  TokenResponse,
  UserRead,
} from '@/types/api';

export async function register(payload: RegisterRequest): Promise<UserRead> {
  const { data } = await api.post<UserRead>('/auth/register', payload);
  return data;
}

export async function login(email: string, password: string): Promise<TokenResponse | null> {
  const attemptEpoch = beginAuthAttempt();
  // Backend uses OAuth2PasswordRequestForm -> application/x-www-form-urlencoded with `username`.
  const form = new URLSearchParams({ username: email, password });
  const { data } = await api.post<TokenResponse>('/auth/login', form, {
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
  });
  return storeTokensIfCurrent(data, attemptEpoch) ? data : null;
}

export type GoogleAuthIntent = 'login' | 'register';

export function getGoogleStartUrl(intent: GoogleAuthIntent): string {
  const params = new URLSearchParams({ intent });
  return `${API_V1_BASE_URL}/auth/google/start?${params.toString()}`;
}

export async function exchangeGoogleCode(code: string): Promise<TokenResponse | null> {
  const attemptEpoch = beginAuthAttempt();
  const { data } = await api.post<TokenResponse>('/auth/google/exchange', { code });
  return storeTokensIfCurrent(data, attemptEpoch) ? data : null;
}

export async function fetchMe(): Promise<AuthUserRead> {
  const { data } = await api.get<AuthUserRead>('/auth/me');
  return data;
}
export async function setPassword(
  password: string,
): Promise<{ message: string }> {
  const { data } = await api.post<{ message: string }>('/auth/set-password', {
    password,
  });
  return data;
}

export async function logout(): Promise<void> {
  const refreshToken = getStoredRefreshToken();
  // Clear local tokens immediately so an in-flight refresh cannot restore the session during logout.
  clearTokens();
  try {
    if (refreshToken) {
      await api.post('/auth/logout', { refresh_token: refreshToken });
    }
  } catch {
    // Always leave local session cleared even if token was already expired/revoked
  }
}

export async function requestPasswordReset(
  email: string,
): Promise<{ message: string }> {
  const { data } = await api.post<{ message: string }>('/auth/forgot-password', {
    email,
  });
  return data;
}

export async function resetPassword(
  token: string,
  password: string,
): Promise<{ message: string }> {
  const { data } = await api.post<{ message: string }>('/auth/reset-password', {
    token,
    password,
  });
  return data;
}