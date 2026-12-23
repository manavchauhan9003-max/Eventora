/** Generates a backend-compatible Idempotency-Key (8-64 chars, [A-Za-z0-9_-]+). */
export function generateIdempotencyKey(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `bk_${crypto.randomUUID().replace(/-/g, '')}`;
  }
  const random = Math.random().toString(36).slice(2, 14);
  return `bk_${Date.now()}_${random}`;
}
