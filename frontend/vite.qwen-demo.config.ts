/** Local-only saved-response demo of the actual App/QuickTop5. No live API. */
import base from './vite.config';
import { defineConfig } from 'vite';
import { createHash } from 'node:crypto';
import { readFileSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import saved from './src/features/search/__fixtures__/simple-http-responses.json';

const root = path.dirname(fileURLToPath(import.meta.url));
const pdfRoot = path.resolve(root, '../backend/dummy_data');
const refs = new Map(Object.values(saved).flatMap((entry) => entry.response.hits.map((hit) =>
  [hit.document.document_id, hit.document.sha256] as const)));

export default defineConfig(({ command }) => {
  if (command !== 'serve') throw new Error('Qwen saved-response demo is development-only');
  const files = new Map<string, string>();
  return {
    ...base, root, envDir: false,
    define: { 'import.meta.env.VITE_QWEN_PREVIEW': JSON.stringify('true'),
      'import.meta.env.VITE_USE_MOCK': JSON.stringify('false'), 'import.meta.env.VITE_EVIDENCE_ANSWER': JSON.stringify('true') },
    plugins: [...(base.plugins ?? []), {
      name: 'local-saved-qwen-sources',
      configureServer(server) {
        server.middlewares.use((request, response, next) => {
          const pathname = (request.url ?? '').split('?')[0];
          if (pathname.startsWith('/api/')) {
            response.statusCode = 403; response.end('Saved-response demo: live APIs are disabled.'); return;
          }
          if (!pathname.startsWith('/saved-pdfs/')) return next();
          const match = pathname.match(/^\/saved-pdfs\/([a-f0-9-]+)\/([a-f0-9]{64})\.pdf$/);
          if (!match || refs.get(match[1]) !== match[2]) { response.statusCode = 404; response.end(); return; }
          try {
            // Match original PDF bytes to the saved DocRef. Never query or load a DB.
            if (!files.has(match[2])) for (const name of readdirSync(pdfRoot).filter((name) => name.endsWith('.pdf'))) {
              const file = path.join(pdfRoot, name);
              const sha = createHash('sha256').update(readFileSync(file)).digest('hex');
              files.set(sha, file);
            }
            const file = files.get(match[2]);
            if (!file) throw new Error('SAVED_PDF_NOT_FOUND');
            const bytes = readFileSync(file);
            if (createHash('sha256').update(bytes).digest('hex') !== match[2]) throw new Error('SAVED_PDF_CHANGED');
            response.setHeader('Content-Type', 'application/pdf'); response.setHeader('Cache-Control', 'no-store');
            response.end(bytes);
          } catch { response.statusCode = 404; response.end('Saved PDF unavailable.'); }
        });
      },
    }],
    server: { host: '127.0.0.1', port: 5198, strictPort: true, proxy: {} },
  };
});
