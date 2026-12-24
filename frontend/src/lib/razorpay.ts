export const RAZORPAY_CHECKOUT_SRC = 'https://checkout.razorpay.com/v1/checkout.js';
export const RAZORPAY_SCRIPT_ATTR = 'data-razorpay-checkout';
const DEFAULT_TIMEOUT_MS = 15_000;
const LOAD_ERROR_MESSAGE =
  'Unable to load Razorpay Checkout. Check your internet connection or ad blocker and try again.';

let inflightLoad: Promise<void> | null = null;

function findExistingScript(): HTMLScriptElement | null {
  return document.querySelector<HTMLScriptElement>(
    `script[src="${RAZORPAY_CHECKOUT_SRC}"], script[${RAZORPAY_SCRIPT_ATTR}="true"]`,
  );
}

/**
 * Lazily load the Razorpay Checkout SDK only when a user initiates payment.
 * Reuses any in-flight or existing script tag to prevent duplicate injection,
 * and cleans up failed script tags so retries work cleanly.
 */
export function loadRazorpayScript(timeoutMs: number = DEFAULT_TIMEOUT_MS): Promise<void> {
  if (typeof window === 'undefined' || typeof document === 'undefined') {
    return Promise.reject(new Error(LOAD_ERROR_MESSAGE));
  }

  if (window.Razorpay) {
    return Promise.resolve();
  }

  if (inflightLoad) {
    return inflightLoad;
  }

  const existing = findExistingScript();
  if (existing?.dataset.loaded === 'true') {
    if (window.Razorpay) {
      return Promise.resolve();
    }
    existing.remove();
  } else if (existing?.dataset.failed === 'true') {
    existing.remove();
  }

  const promise = new Promise<void>((resolve, reject) => {
    const script =
      findExistingScript() ??
      (() => {
        const el = document.createElement('script');
        el.src = RAZORPAY_CHECKOUT_SRC;
        el.async = true;
        el.setAttribute(RAZORPAY_SCRIPT_ATTR, 'true');
        return el;
      })();

    const isNew = !script.parentNode;
    let settled = false;

    const cleanupListeners = () => {
      script.removeEventListener('load', handleLoad);
      script.removeEventListener('error', handleError);
      window.clearTimeout(timerId);
    };

    const fail = () => {
      if (settled) return;
      settled = true;
      cleanupListeners();
      script.dataset.failed = 'true';
      delete script.dataset.loading;
      script.remove();
      inflightLoad = null;
      reject(new Error(LOAD_ERROR_MESSAGE));
    };

    const handleLoad = () => {
      if (settled) return;
      if (!window.Razorpay) {
        fail();
        return;
      }
      settled = true;
      cleanupListeners();
      script.dataset.loaded = 'true';
      delete script.dataset.loading;
      inflightLoad = null;
      resolve();
    };

    const handleError = () => {
      fail();
    };

    const timerId = window.setTimeout(fail, timeoutMs);

    script.dataset.loading = 'true';
    script.addEventListener('load', handleLoad);
    script.addEventListener('error', handleError);

    if (isNew) {
      document.head.appendChild(script);
    }
  });

  inflightLoad = promise;
  return promise;
}

/** Reset module-level in-flight state (for unit tests only). */
export function _resetRazorpayLoaderForTests(): void {
  inflightLoad = null;
}
