import { getHomePathForRole } from './format.ts';

const SAFE_BASE_ORIGIN = 'https://eventora.invalid';
// Reject ASCII control characters (NUL..US and DEL), including CR, LF, and TAB.
// eslint-disable-next-line no-control-regex
const CONTROL_CHAR_RE = /[\u0000-\u001F\u007F]/;
const MAX_REDIRECT_LENGTH = 2048;

export interface RedirectLocationLike {
  pathname?: unknown;
  search?: unknown;
  hash?: unknown;
}

function hasDotSegment(pathValue: string): boolean {
  return pathValue.split('/').some((segment) => segment === '.' || segment === '..');
}

function isUnsafePathRepresentation(pathValue: string): boolean {
  return (
    CONTROL_CHAR_RE.test(pathValue) ||
    pathValue.includes('\\') ||
    !pathValue.startsWith('/') ||
    pathValue.startsWith('//') ||
    pathValue.includes('//') ||
    hasDotSegment(pathValue)
  );
}

/**
 * Validate a candidate post-login internal return path (string or React Router Location-like).
 *
 * Path policy:
 * - Must start with exactly one '/' and contain no backslashes, control chars, or '//' segments.
 * - Dot-segment paths ('.' / '..'), raw or percent-encoded, are rejected rather than normalized
 *   so validation can never silently redirect to a different route.
 * - Double-encoded path separators/dot-segments (e.g. '/%252f%252fevil.example') are rejected.
 * - The WHATWG-normalized decoded pathname must match the supplied decoded pathname exactly.
 *
 * Query & hash policy:
 * - Legitimate query strings and hash fragments are preserved when well-formed and free of
 *   control characters. Nested encodings inside query values are NOT interpreted as redirects.
 */
export function sanitizeRedirectPath(candidate: unknown): string | null {
  let raw: string | null = null;

  if (typeof candidate === 'string') {
    raw = candidate;
  } else if (candidate && typeof candidate === 'object') {
    const loc = candidate as RedirectLocationLike;
    if (typeof loc.pathname === 'string') {
      const search = typeof loc.search === 'string' ? loc.search : '';
      const hash = typeof loc.hash === 'string' ? loc.hash : '';
      raw = `${loc.pathname}${search}${hash}`;
    }
  }

  if (!raw || raw.length > MAX_REDIRECT_LENGTH) {
    return null;
  }

  if (raw !== raw.trim() || CONTROL_CHAR_RE.test(raw)) {
    return null;
  }

  // Must start with exactly one '/' (rejects '//evil', schemes like 'https:' or 'javascript:', relative paths).
  if (!raw.startsWith('/') || raw.startsWith('//')) {
    return null;
  }

  // Reject backslashes anywhere (browsers normalize '\' to '/' in URL parsing).
  if (raw.includes('\\')) {
    return null;
  }

  // Inspect only the path component for dot-segments, separators, and double-encoding.
  const pathPart = raw.split(/[?#]/, 1)[0];
  if (isUnsafePathRepresentation(pathPart)) {
    return null;
  }

  let decodedPath: string;
  try {
    decodedPath = decodeURIComponent(pathPart);
  } catch {
    return null;
  }
  if (isUnsafePathRepresentation(decodedPath)) {
    return null;
  }

  // Catch double-encoded path tricks (e.g. '/%252f%252fevil.example', '/%252e%252e/admin')
  // without applying recursive decoding to query values.
  let doubleDecodedPath: string;
  try {
    doubleDecodedPath = decodeURIComponent(decodedPath);
  } catch {
    return null;
  }
  if (doubleDecodedPath !== decodedPath && isUnsafePathRepresentation(doubleDecodedPath)) {
    return null;
  }

  // Ensure the full string has valid percent-encoding and no encoded control characters.
  let decodedFull: string;
  try {
    decodedFull = decodeURIComponent(raw);
  } catch {
    return null;
  }
  if (CONTROL_CHAR_RE.test(decodedFull)) {
    return null;
  }

  // Parse with the standard WHATWG URL parser against a synthetic sentinel origin
  // to verify browser normalization cannot change the origin or silently alter the pathname.
  let parsed: URL;
  try {
    parsed = new URL(raw, SAFE_BASE_ORIGIN);
  } catch {
    return null;
  }
  if (
    parsed.origin !== SAFE_BASE_ORIGIN ||
    parsed.protocol !== 'https:' ||
    !parsed.pathname.startsWith('/') ||
    parsed.pathname.startsWith('//')
  ) {
    return null;
  }

  let normalizedDecodedPath: string;
  try {
    normalizedDecodedPath = decodeURIComponent(parsed.pathname);
  } catch {
    return null;
  }
  if (
    isUnsafePathRepresentation(normalizedDecodedPath) ||
    normalizedDecodedPath !== decodedPath
  ) {
    return null;
  }

  return `${parsed.pathname}${parsed.search}${parsed.hash}`;
}

/** Return the validated internal return path, or fall back to the user's role-based home path. */
export function resolvePostLoginRedirect(candidate: unknown, role: string | undefined): string {
  return sanitizeRedirectPath(candidate) ?? getHomePathForRole(role);
}
