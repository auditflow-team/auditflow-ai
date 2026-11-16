import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BackRoomProvider } from '@/features/back-room-frame/BackRoomFrame';
import type { ActionItem } from '@/shared/contracts';
import type { AutoSearchResponse } from './autoSearchApi';
import { verifyAnswerResponse, verifyOptionalAnswerResponse } from './answerApi';

const adapters = vi.hoisted(() => ({ pdf: vi.fn(), get: vi.fn(), select: vi.fn(), submit: vi.fn() }));
vi.mock('@/mocks', async (original) => ({ ...(await original<typeof import('@/mocks')>()), USE_MOCK: false }));
vi.mock('./answerApi', async (original) => ({ ...(await original<typeof import('./answerApi')>()), EVIDENCE_ANSWER_UI: true }));
vi.mock('@/features/pdf-viewer/internalPdfApi', () => ({ createInternalPdfResolver: () => adapters.pdf }));
vi.mock('@/features/evidence/api', async (original) => ({ ...(await original<typeof import('@/features/evidence/api')>()),
  getEvidence: adapters.get, selectEvidence: adapters.select, submitEvidence: adapters.submit }));
const { QuickTop5 } = await import('@/features/back-room/QuickTop5');
const saved = JSON.parse(readFileSync(resolve(process.cwd(), 'src/features/search/__fixtures__/simple-http-responses.json'), 'utf8')) as
  Record<string, { response: AutoSearchResponse; item: ActionItem }>;
const original = () => structuredClone(saved.dates.response);
const item = saved.dates.item;

function mount(payload: AutoSearchResponse, httpStatus = 200) {
  const fetcher = vi.fn(async (url: string, init: RequestInit) => {
    if (url.endsWith('/auto-search')) return new Response(JSON.stringify(payload), { status: httpStatus });
    if (url.endsWith('/evidence/precheck')) {
      const { documents } = JSON.parse(init.body as string);
      return new Response(JSON.stringify({ action_item_id: item.id, final: false, rule_set_version: 'test-only',
        context_check_status: 'RUN', checked_at: '2026-11-16T00:00:00Z',
        results: documents.map((document: unknown) => ({ document, verdict: 'CLEAR', findings: [] })) }));
    }
    throw new Error('Unexpected request');
  });
  vi.stubGlobal('fetch', fetcher);
  render(<QueryClientProvider client={new QueryClient()}>
    <BackRoomProvider context={{ action_item_id: item.id, audit_session_id: item.audit_session_id, department_code: 'QA',
      actor: { actor_id: item.assignee_id!, role: 'ASSIGNEE', department_code: 'QA' } }}>
      <QuickTop5 item={item} />
    </BackRoomProvider>
  </QueryClientProvider>);
  return fetcher;
}

beforeEach(() => {
  adapters.pdf.mockReset().mockImplementation(async (document) => ({ status: 'allowed', document,
    source: { kind: 'url', url: `${window.location.origin}/verified.pdf` } }));
  adapters.get.mockReset().mockResolvedValueOnce({ selections: [], row_version: 1 }).mockResolvedValue({
    selections: [{ status: 'SELECTED', document: saved.dates.response.hits[0].document }], row_version: 2 });
  adapters.select.mockReset().mockResolvedValue({});
  adapters.submit.mockReset().mockResolvedValue({ validation: { passed: true } });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it.each(['none', 'partial', 'all', 'unavailable', 'no-evidence', 'document-search'])(
  'keeps original Top5/title/order and precheck on %s summary failure', async (failure) => {
    const payload = original();
    if (failure === 'partial') payload.citations.filter((c) => c.document.document_id === payload.hits[0].document.document_id).forEach((c) => { c.page = 0; });
    if (failure === 'all') payload.citations.forEach((c) => { c.page = 0; });
    if (['unavailable', 'no-evidence', 'document-search'].includes(failure)) {
      payload.answer_status = failure === 'unavailable' ? 'UNAVAILABLE' : failure === 'no-evidence' ? 'NO_EVIDENCE' : 'NOT_REQUESTED';
      if (failure === 'document-search') payload.route = 'DOCUMENT_SEARCH';
      payload.claims = []; payload.citations = []; payload.grounded_answer = null;
    }
    const fetcher = mount(payload);
    await waitFor(() => expect(screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual(payload.hits.map((h) => h.title)));
    expect(screen.getAllByRole('button', { name: 'PDF 열기' })).toHaveLength(5);
    expect(screen.getAllByRole('button', { name: '제출' }).every((b) => !(b as HTMLButtonElement).disabled)).toBe(true);
    expect(screen.queryAllByLabelText('문서별 요약')).toHaveLength(failure === 'none' ? 5 : failure === 'partial' ? 4 : 0);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.queryByTestId('auto-search-query')).toBeNull();
    expect(screen.queryByText(payload.request_text)).toBeNull();
    await waitFor(() => expect(fetcher.mock.calls.filter(([url]) => url.endsWith('/evidence/precheck'))).toHaveLength(1));
    expect(screen.getAllByText(/CLEAR · 미리 검사/)).toHaveLength(5);
  });

it('summary failure does not block the existing PDF open or select/submit flow', async () => {
  const payload = original(); payload.citations.forEach((c) => { c.page = 0; });
  mount(payload);
  fireEvent.click((await screen.findAllByRole('button', { name: 'PDF 열기' }))[0]);
  await waitFor(() => expect(screen.getByTitle('PDF 증빙').getAttribute('src')).toContain(`#page=${payload.hits[0].page}`));
  expect(adapters.pdf).toHaveBeenCalledWith(payload.hits[0].document, expect.any(AbortSignal));
  fireEvent.click(screen.getAllByRole('button', { name: '제출' })[0]);
  await waitFor(() => expect(adapters.submit).toHaveBeenCalledWith(item.id, 2, expect.objectContaining({ actor_id: item.assignee_id })));
  expect(adapters.select).toHaveBeenCalledWith(item.id, payload.hits[0].document, expect.any(Object));
});

it('does not downgrade a backend search error into a successful empty summary', async () => {
  mount(original(), 503);
  expect(await screen.findByRole('alert')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'PDF 열기' })).toBeNull();
});

it('keeps strict contract validation and rejects malformed search data', () => {
  const payload = original(); payload.citations[0].page = 0;
  expect(() => verifyAnswerResponse(payload, item.id)).toThrow();
  const optional = verifyOptionalAnswerResponse(payload, item.id);
  expect(optional.hits).toEqual(payload.hits);
  expect(optional.citations.every((c) => c.page > 0)).toBe(true);
  expect(optional.claims.every((c) => payload.claims.some((original) => original.statement === c.statement && original.citation_id === c.citation_id))).toBe(true);
  payload.hits[0].rank = 99;
  expect(() => verifyOptionalAnswerResponse(payload, item.id)).toThrow();
});

it('hides ambiguous or unknown evidence IDs without inventing replacements', () => {
  const payload = original(); payload.citations = [payload.citations[0], { ...payload.citations[0], page: 4 }];
  const optional = verifyOptionalAnswerResponse(payload, item.id);
  expect(optional.hits).toEqual(payload.hits);
  expect(optional.claims).toEqual([]); expect(optional.citations).toEqual([]);
});
