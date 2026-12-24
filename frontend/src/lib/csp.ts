const RAZORPAY_SCRIPT_ORIGIN = 'https://checkout.razorpay.com';
const RAZORPAY_API_ORIGIN = 'https://api.razorpay.com';
const RAZORPAY_TELEMETRY_ORIGIN = 'https://lumberjack.razorpay.com';
const RAZORPAY_CDN_ORIGIN = 'https://cdn.razorpay.com';
const GOOGLE_FONTS_STYLE_ORIGIN = 'https://fonts.googleapis.com';
const GOOGLE_FONTS_FONT_ORIGIN = 'https://fonts.gstatic.com';

export interface BuildCspOptions {
  apiBaseUrl?: string;
  includeFrameAncestors?: boolean;
}

function extractHttpOrigin(url?: string): string | null {
  const trimmed = url?.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
      return parsed.origin;
    }
  } catch {
    // Ignore relative or invalid URLs; 'self' already covers same-origin paths.
  }
  return null;
}

/**
 * Build a restrictive Content Security Policy for the Eventora frontend SPA.
 * - No 'unsafe-eval', no 'unsafe-inline' in script-src, no wildcard '*'.
 * - style-src includes 'unsafe-inline' because React runtime style attributes,
 *   recharts, sonner, and Razorpay Checkout inject inline styles without nonces
 *   in a static Vite SPA.
 * - frame-ancestors is included only for HTTP headers (browsers ignore it in <meta>).
 */
export function buildFrontendCsp(options: BuildCspOptions = {}): string {
  const connectSources = [
    "'self'",
    RAZORPAY_API_ORIGIN,
    RAZORPAY_SCRIPT_ORIGIN,
    RAZORPAY_TELEMETRY_ORIGIN,
  ];
  const imgSources = ["'self'", 'data:', 'blob:', RAZORPAY_CDN_ORIGIN];
  const apiOrigin = extractHttpOrigin(options.apiBaseUrl);
  if (apiOrigin) {
    if (!connectSources.includes(apiOrigin)) {
      connectSources.push(apiOrigin);
    }
    if (!imgSources.includes(apiOrigin)) {
      imgSources.push(apiOrigin);
    }
  }
  // Intentional product requirement: organizers may supply arbitrary external HTTPS banner URLs.
  // Plain http:// banner URLs remain blocked. Tighten by replacing 'https:' with a CDN origin
  // if external banner URLs are later restricted to uploaded/proxied assets only.
  imgSources.push('https:');

  const directives = [
    "default-src 'self'",
    `script-src 'self' ${RAZORPAY_SCRIPT_ORIGIN}`,
    `style-src 'self' 'unsafe-inline' ${GOOGLE_FONTS_STYLE_ORIGIN}`,
    `font-src 'self' ${GOOGLE_FONTS_FONT_ORIGIN}`,
    `img-src ${imgSources.join(' ')}`,
    `connect-src ${connectSources.join(' ')}`,
    `frame-src ${RAZORPAY_API_ORIGIN} ${RAZORPAY_SCRIPT_ORIGIN}`,
    // blob: is required for inline PDF ticket preview (<object data={blobUrl}>) in PdfPreviewModal.tsx.
    // Can be tightened to 'none' only if inline <object> preview is removed or replaced.
    'object-src blob:',
    "media-src 'self' blob:",
    "base-uri 'self'",
    "form-action 'self'",
  ];

  if (options.includeFrameAncestors) {
    directives.push("frame-ancestors 'none'");
  }

  return directives.join('; ');
}

export function escapeHtmlAttribute(value: string): string {
  return value.replaceAll('&', '&amp;').replaceAll('"', '&quot;');
}
