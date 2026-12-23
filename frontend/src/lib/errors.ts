import axios from 'axios';

export interface ParsedApiError {
  message: string;
  status?: number;
  code?: string;
  retryAfter?: string;
}

interface ValidationIssue {
  loc?: Array<string | number>;
  msg?: string;
}

export function parseApiError(error: unknown, fallback = 'Something went wrong. Please try again.'): ParsedApiError {
  if (axios.isAxiosError(error)) {
    const status = error.response?.status;
    const retryAfter = error.response?.headers?.['retry-after'] as string | undefined;

    if (!error.response) {
      return {
        message: 'Unable to reach the Eventora server. Please check that the API is running.',
        status: undefined,
      };
    }

    if (status === 429) {
      const wait = retryAfter ? ` Please wait ${retryAfter} seconds and try again.` : ' Please slow down and try again shortly.';
      return { message: `Too many requests.${wait}`, status, retryAfter };
    }

    const data = error.response.data as { detail?: unknown } | undefined;
    const detail = data?.detail;

    if (typeof detail === 'string' && detail.trim()) {
      return { message: detail, status };
    }

    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as ValidationIssue;
      const field = Array.isArray(first.loc) ? first.loc.filter((p) => p !== 'body' && p !== 'query').join('.') : '';
      const msg = first.msg?.replace(/^Value error,\s*/i, '') || fallback;
      return {
        message: field ? `${field}: ${msg}` : msg,
        status,
      };
    }

    if (detail && typeof detail === 'object') {
      const obj = detail as { code?: string; message?: string };
      if (obj.message) {
        return { message: obj.message, status, code: obj.code };
      }
    }

    return { message: error.message || fallback, status };
  }

  if (error instanceof Error && error.message) {
    return { message: error.message };
  }

  return { message: fallback };
}

export function getErrorMessage(error: unknown, fallback?: string): string {
  return parseApiError(error, fallback).message;
}
