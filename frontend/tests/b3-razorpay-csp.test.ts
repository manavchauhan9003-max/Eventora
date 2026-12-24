import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { describe, it, beforeEach, afterEach } from 'node:test';
import { buildFrontendCsp, escapeHtmlAttribute } from '../src/lib/csp.ts';
import {
  RAZORPAY_CHECKOUT_SRC,
  RAZORPAY_SCRIPT_ATTR,
  _resetRazorpayLoaderForTests,
  loadRazorpayScript,
} from '../src/lib/razorpay.ts';

interface MockScriptElement {
  src: string;
  async: boolean;
  dataset: Record<string, string | undefined>;
  attrs: Record<string, string>;
  parentNode: MockParent | null;
  listeners: Map<string, Set<() => void>>;
  setAttribute: (name: string, value: string) => void;
  addEventListener: (event: string, cb: () => void) => void;
  removeEventListener: (event: string, cb: () => void) => void;
  emit: (event: string) => void;
  remove: () => void;
}

interface MockParent {
  children: MockScriptElement[];
  appendChild: (el: MockScriptElement) => MockScriptElement;
}

function createMockDom() {
  const head: MockParent = {
    children: [],
    appendChild(el) {
      el.parentNode = head;
      head.children.push(el);
      return el;
    },
  };

  const mockDocument = {
    head,
    createElement(tag: string): MockScriptElement {
      assert.equal(tag, 'script');
      const el: MockScriptElement = {
        src: '',
        async: false,
        dataset: {},
        attrs: {},
        parentNode: null,
        listeners: new Map(),
        setAttribute(name, value) {
          el.attrs[name] = value;
        },
        addEventListener(event, cb) {
          const set = el.listeners.get(event) ?? new Set();
          set.add(cb);
          el.listeners.set(event, set);
        },
        removeEventListener(event, cb) {
          el.listeners.get(event)?.delete(cb);
        },
        emit(event) {
          for (const cb of [...(el.listeners.get(event) ?? [])]) {
            cb();
          }
        },
        remove() {
          if (el.parentNode) {
            const idx = el.parentNode.children.indexOf(el);
            if (idx >= 0) el.parentNode.children.splice(idx, 1);
            el.parentNode = null;
          }
        },
      };
      return el;
    },
    querySelector(selector: string): MockScriptElement | null {
      return (
        head.children.find(
          (el) =>
            (selector.includes(RAZORPAY_CHECKOUT_SRC) && el.src === RAZORPAY_CHECKOUT_SRC) ||
            (selector.includes(RAZORPAY_SCRIPT_ATTR) && el.attrs[RAZORPAY_SCRIPT_ATTR] === 'true'),
        ) ?? null
      );
    },
  };

  const mockWindow: Record<string, unknown> = {
    setTimeout: globalThis.setTimeout.bind(globalThis),
    clearTimeout: globalThis.clearTimeout.bind(globalThis),
  };

  return { head, mockDocument, mockWindow };
}

function parseDirectives(csp: string): Map<string, string[]> {
  const map = new Map<string, string[]>();
  for (const raw of csp.split(';')) {
    const trimmed = raw.trim();
    if (!trimmed) continue;
    const [name, ...values] = trimmed.split(/\s+/);
    map.set(name, values);
  }
  return map;
}

describe('Razorpay lazy loading (Phase B3)', () => {
  const origWindow = globalThis.window;
  const origDocument = globalThis.document;

  beforeEach(() => {
    _resetRazorpayLoaderForTests();
  });

  afterEach(() => {
    _resetRazorpayLoaderForTests();
    Object.defineProperty(globalThis, 'window', { value: origWindow, configurable: true, writable: true });
    Object.defineProperty(globalThis, 'document', { value: origDocument, configurable: true, writable: true });
  });

  it('does not load Razorpay globally in frontend/index.html', () => {
    const indexHtml = fs.readFileSync(path.resolve('index.html'), 'utf8');
    assert.equal(indexHtml.includes('checkout.razorpay.com'), false);
    assert.doesNotMatch(indexHtml, /<script[^>]*razorpay/i);
  });

  it('loads the Razorpay script on demand and resolves when window.Razorpay is ready', async () => {
    const { head, mockDocument, mockWindow } = createMockDom();
    Object.defineProperty(globalThis, 'window', { value: mockWindow, configurable: true, writable: true });
    Object.defineProperty(globalThis, 'document', { value: mockDocument, configurable: true, writable: true });

    const promise = loadRazorpayScript();
    assert.equal(head.children.length, 1);
    const script = head.children[0];
    assert.equal(script.src, RAZORPAY_CHECKOUT_SRC);
    assert.equal(script.async, true);
    assert.equal(script.attrs[RAZORPAY_SCRIPT_ATTR], 'true');

    mockWindow.Razorpay = class FakeRazorpay {};
    script.emit('load');
    await promise;
    assert.equal(script.dataset.loaded, 'true');
  });

  it('prevents duplicate script injection on concurrent and repeated calls', async () => {
    const { head, mockDocument, mockWindow } = createMockDom();
    Object.defineProperty(globalThis, 'window', { value: mockWindow, configurable: true, writable: true });
    Object.defineProperty(globalThis, 'document', { value: mockDocument, configurable: true, writable: true });

    const p1 = loadRazorpayScript();
    const p2 = loadRazorpayScript();
    assert.equal(p1, p2);
    assert.equal(head.children.length, 1);

    mockWindow.Razorpay = class FakeRazorpay {};
    head.children[0].emit('load');
    await Promise.all([p1, p2]);

    await loadRazorpayScript();
    assert.equal(head.children.length, 1);
  });

  it('handles load errors gracefully, removes failed script, and allows retry', async () => {
    const { head, mockDocument, mockWindow } = createMockDom();
    Object.defineProperty(globalThis, 'window', { value: mockWindow, configurable: true, writable: true });
    Object.defineProperty(globalThis, 'document', { value: mockDocument, configurable: true, writable: true });

    const failed = loadRazorpayScript();
    assert.equal(head.children.length, 1);
    head.children[0].emit('error');

    await assert.rejects(failed, /Unable to load Razorpay Checkout/i);
    assert.equal(head.children.length, 0);

    // Retry injects a fresh script and succeeds.
    const retry = loadRazorpayScript();
    assert.equal(head.children.length, 1);
    mockWindow.Razorpay = class FakeRazorpay {};
    head.children[0].emit('load');
    await retry;
    assert.equal(head.children.length, 1);
  });

  it('rejects if script fires load without exposing window.Razorpay', async () => {
    const { head, mockDocument, mockWindow } = createMockDom();
    Object.defineProperty(globalThis, 'window', { value: mockWindow, configurable: true, writable: true });
    Object.defineProperty(globalThis, 'document', { value: mockDocument, configurable: true, writable: true });

    const promise = loadRazorpayScript();
    head.children[0].emit('load');
    await assert.rejects(promise, /Unable to load Razorpay Checkout/i);
    assert.equal(head.children.length, 0);
  });
});

describe('Content Security Policy (Phase B3)', () => {
  it('contains all required sources and excludes unsafe-eval, script unsafe-inline, and wildcards', () => {
    const metaCsp = buildFrontendCsp({ includeFrameAncestors: false });
    const httpCsp = buildFrontendCsp({
      apiBaseUrl: 'https://api.eventora.example.com/api/v1',
      includeFrameAncestors: true,
    });

    for (const csp of [metaCsp, httpCsp]) {
      assert.equal(csp.includes('unsafe-eval'), false);
      assert.equal(csp.includes('*'), false);

      const d = parseDirectives(csp);
      assert.deepEqual(d.get('default-src'), ["'self'"]);
      assert.deepEqual(d.get('script-src'), ["'self'", 'https://checkout.razorpay.com']);
      assert.equal(d.get('script-src')?.includes("'unsafe-inline'"), false);
      assert.deepEqual(d.get('style-src'), ["'self'", "'unsafe-inline'", 'https://fonts.googleapis.com']);
      assert.deepEqual(d.get('font-src'), ["'self'", 'https://fonts.gstatic.com']);
      assert.ok(d.get('img-src')?.includes('https://cdn.razorpay.com'));
      assert.ok(d.get('img-src')?.includes('blob:'));
      assert.ok(d.get('connect-src')?.includes('https://api.razorpay.com'));
      assert.ok(d.get('connect-src')?.includes('https://checkout.razorpay.com'));
      assert.ok(d.get('connect-src')?.includes('https://lumberjack.razorpay.com'));
      assert.deepEqual(d.get('frame-src'), ['https://api.razorpay.com', 'https://checkout.razorpay.com']);
      assert.deepEqual(d.get('object-src'), ['blob:']);
      assert.deepEqual(d.get('base-uri'), ["'self'"]);
      assert.deepEqual(d.get('form-action'), ["'self'"]);
    }

    assert.equal(parseDirectives(metaCsp).has('frame-ancestors'), false);
    assert.deepEqual(parseDirectives(httpCsp).get('frame-ancestors'), ["'none'"]);
    assert.ok(parseDirectives(httpCsp).get('connect-src')?.includes('https://api.eventora.example.com'));
    assert.ok(parseDirectives(httpCsp).get('img-src')?.includes('https://api.eventora.example.com'));
    assert.equal(httpCsp.includes('/api/v1'), false);
  });

  it('escapes HTML attribute characters safely and ignores malformed API base URLs', () => {
    const csp = buildFrontendCsp({ apiBaseUrl: 'javascript:alert(1)' });
    assert.equal(csp.includes('javascript:'), false);
    assert.equal(escapeHtmlAttribute('a&b"c'), 'a&amp;b&quot;c');
  });

  it('injects CSP meta tag without global Razorpay script into built dist/index.html', () => {
    const distPath = path.resolve('dist/index.html');
    assert.ok(fs.existsSync(distPath), 'Expected frontend/dist/index.html to exist after build');
    const html = fs.readFileSync(distPath, 'utf8');
    assert.match(html, /<meta\s+http-equiv="Content-Security-Policy"\s+content="[^"]+"/i);
    assert.equal(html.includes('checkout.razorpay.com/v1/checkout.js'), false);
    assert.equal(html.includes('unsafe-eval'), false);
    assert.equal(html.includes('frame-ancestors'), false);
  });
});
