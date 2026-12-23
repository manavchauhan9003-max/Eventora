import { API_V1_BASE_URL, api, clearTokens, getStoredRefreshToken, storeTokens } from './client';
import type {
  GoogleLinkStartResponse,
  RegisterRequest,
  TokenResponse,
  UserRead,
} from '@/types/api';

export async function register(payload: RegisterRequest): Promise<UserRead> {
  const { data } = await api.post<UserRead>('/auth/register', payload);
  return data;
}

export async function login(email: string, password: string): Promise<TokenResponse> {
  // Backend uses OAuth2PasswordRequestForm -> application/x-www-form-urlencoded with `username`.
  const form = new URLSearchParams({ username: email, password });
  const { data } = await api.post<TokenResponse>('/auth/login', form, {
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
  });
  storeTokens(data);
  return data;
}

export function getGoogleStartUrl(): string {
  return `${API_V1_BASE_URL}/auth/google/start`;
}

export async function exchangeGoogleCode(code: string): Promise<TokenResponse> {
  const { data } = await api.post<TokenResponse>('/auth/google/exchange', { code });
  storeTokens(data);
  return data;
}

export async function startGoogleLink(): Promise<GoogleLinkStartResponse> {
  const { data } = await api.post<GoogleLinkStartResponse>('/auth/google/link/start');
  return data;
}

export async function fetchMe(): Promise<UserRead> {
  const { data } = await api.get<UserRead>('/auth/me');
  return data;
}

export async function logout(): Promise<void> {
  const refreshToken = getStoredRefreshToken();
  try {
    if (refreshToken) {
      await api.post('/auth/logout', { refresh_token: refreshToken });
    }
  } catch {
    // Always clear local session even if token was already expired/revoked
  } finally {
    clearTokens();
  }
}
