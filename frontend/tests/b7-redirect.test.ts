import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { describe, it } from 'node:test';
import { resolvePostLoginRedirect, sanitizeRedirectPath } from '../src/lib/redirect.ts';

describe('Login redirect path validation (Phase B7)', () => {
  it('accepts legitimate local paths including query strings and hash fragments', () => {
    assert.equal(sanitizeRedirectPath('/events'), '/events');
    assert.equal(sanitizeRedirectPath('/events/123?tab=details'), '/events/123?tab=details');
    assert.equal(sanitizeRedirectPath('/profile#settings'), '/profile#settings');
    assert.equal(
      sanitizeRedirectPath({ pathname: '/events/42', search: '?tab=tickets', hash: '#top' }),
      '/events/42?tab=tickets#top',
    );
    assert.equal(
      sanitizeRedirectPath({ pathname: '/my/bookings/7' }),
      '/my/bookings/7',
    );
    assert.equal(
      sanitizeRedirectPath('/events?return=https%3A%2F%2Fexample.com'),
      '/events?return=https%3A%2F%2Fexample.com',
    );
  });

  it('rejects protocol-relative, absolute external, and scheme-based URLs', () => {
    const unsafe = [
      '//evil.example',
      '///evil.example',
      '////evil.example/path',
      'https://evil.example',
      'http://evil.example/events',
      'javascript:alert(1)',
      'JAVASCRIPT:alert(1)',
      'data:text/html,<script>alert(1)</script>',
      'ftp://evil.example/file',
      'events/123',
      '../admin',
    ];
    for (const candidate of unsafe) {
      assert.equal(sanitizeRedirectPath(candidate), null, `Expected rejection for ${candidate}`);
    }
  });

  it('rejects backslash-based and encoded protocol-relative or backslash paths', () => {
    const unsafe = [
      '/\\evil.example',
      '\\\\evil.example',
      '/events\\..\\admin',
      '/%2fevil.example',
      '/%2F/evil.example',
      '/%5cevil.example',
      '/%5Cevil.example',
      '%2f%2fevil.example',
      { pathname: '//evil.example', search: '?a=1' },
      { pathname: '/\\evil.example' },
    ];
    for (const candidate of unsafe) {
      assert.equal(
        sanitizeRedirectPath(candidate),
        null,
        `Expected rejection for ${JSON.stringify(candidate)}`,
      );
    }
  });

  it('rejects dot-segment, URL-normalized, and double-encoded path tricks', () => {
    const unsafe = [
      '/events/../admin',
      '/./admin',
      '/%2e%2e/admin',
      '/%2E%2E/admin',
      '/%2e/admin',
      '/events/..',
      '/events/.',
      '/events//admin',
      '/%252f%252fevil.example',
      '/%252e%252e/admin',
      '/%255cevil.example',
      { pathname: '/events/../admin' },
      { pathname: '/./admin', search: '?x=1' },
    ];
    for (const candidate of unsafe) {
      assert.equal(
        sanitizeRedirectPath(candidate),
        null,
        `Expected rejection for ${JSON.stringify(candidate)}`,
      );
    }
  });

  it('preserves inert encoded values inside query strings without treating them as redirects', () => {
    assert.equal(
      sanitizeRedirectPath('/events?next=%2F%2Fevil.example'),
      '/events?next=%2F%2Fevil.example',
    );
    assert.equal(
      sanitizeRedirectPath('/events?return=https%3A%2F%2Fexample.com&tab=all'),
      '/events?return=https%3A%2F%2Fexample.com&tab=all',
    );
  });

  it('rejects control characters and malformed percent-encoding', () => {
    const unsafe = [
      '/events\r\nSet-Cookie: a=b',
      '/events\nLocation: https://evil.example',
      '/\tevil.example',
      '/events\u0000',
      '/events\u007f',
      '/%09/evil.example',
      '/events?x=%0d%0a',
      '/events/%E0%A4%A',
      '/events?bad=%ZZ',
      '/events#bad=%E0%A4',
      '  /events',
      '/events  ',
    ];
    for (const candidate of unsafe) {
      assert.equal(
        sanitizeRedirectPath(candidate),
        null,
        `Expected rejection for ${JSON.stringify(candidate)}`,
      );
    }
  });

  it('rejects empty, null, undefined, non-string, and overly long values', () => {
    for (const candidate of ['', '   ', null, undefined, 123, {}, { pathname: null }, `/${'a'.repeat(2050)}`]) {
      assert.equal(sanitizeRedirectPath(candidate), null);
    }
  });

  it('falls back to role-based home paths when redirect is missing or unsafe', () => {
    assert.equal(resolvePostLoginRedirect('//evil.example', 'admin'), '/admin');
    assert.equal(resolvePostLoginRedirect('https://evil.example', 'organizer'), '/organizer');
    assert.equal(resolvePostLoginRedirect('javascript:alert(1)', 'customer'), '/events');
    assert.equal(resolvePostLoginRedirect(undefined, 'admin'), '/admin');
    assert.equal(resolvePostLoginRedirect(null, 'organizer'), '/organizer');
    assert.equal(resolvePostLoginRedirect('', undefined), '/events');

    // Valid local path overrides the default home path.
    assert.equal(resolvePostLoginRedirect('/profile#settings', 'admin'), '/profile#settings');
    assert.equal(resolvePostLoginRedirect('/events/123?tab=details', 'customer'), '/events/123?tab=details');
  });

  it('wires LoginPage and GoogleCallbackPage through the centralized validator', () => {
    const loginSource = fs.readFileSync(path.resolve('src/pages/auth/LoginPage.tsx'), 'utf8');
    const callbackSource = fs.readFileSync(
      path.resolve('src/pages/auth/GoogleCallbackPage.tsx'),
      'utf8',
    );
    assert.equal(loginSource.includes('resolvePostLoginRedirect('), true);
    assert.equal(callbackSource.includes('resolvePostLoginRedirect('), true);
    // Ensure GoogleCallbackPage never reads redirect targets from URL query params.
    assert.equal(callbackSource.includes("searchParams.get('from')"), false);
    assert.equal(callbackSource.includes("searchParams.get('next')"), false);
    assert.equal(callbackSource.includes("searchParams.get('redirect')"), false);
  });
});
