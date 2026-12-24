import { defineConfig, loadEnv, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import path from 'node:path';
import { buildFrontendCsp, escapeHtmlAttribute } from './src/lib/csp.ts';

function cspMetaPlugin(apiBaseUrl?: string): Plugin {
  const cspContent = escapeHtmlAttribute(
    buildFrontendCsp({ apiBaseUrl, includeFrameAncestors: false }),
  );
  return {
    name: 'eventora-csp-meta',
    // Production builds contain no inline HMR scripts, so strict script-src applies cleanly.
    apply: 'build',
    transformIndexHtml(html) {
      const metaTag = `    <meta http-equiv="Content-Security-Policy" content="${cspContent}" />\n`;
      return html.replace('</head>', `${metaTag}  </head>`);
    },
  };
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  // Default backend target is http://127.0.0.1:8000 (override only if needed via VITE_PROXY_TARGET).
  const proxyTarget =
    process.env.VITE_PROXY_TARGET || env.VITE_PROXY_TARGET || 'http://127.0.0.1:8000';
  const apiBaseUrl = process.env.VITE_API_BASE_URL || env.VITE_API_BASE_URL || '';
  const httpCspHeader = buildFrontendCsp({ apiBaseUrl, includeFrameAncestors: true });

  const proxy = {
    '/api': {
      target: proxyTarget,
      changeOrigin: true,
    },
    '/health': {
      target: proxyTarget,
      changeOrigin: true,
    },
  };

  return {
    plugins: [react(), tailwindcss(), cspMetaPlugin(apiBaseUrl)],
    resolve: {
      alias: {
        '@': path.resolve(__dirname, './src'),
      },
    },
    server: {
      port: 5173,
      proxy,
    },
    preview: {
      port: 4173,
      proxy,
      headers: {
        'Content-Security-Policy': httpCspHeader,
      },
    },
  };
});
