import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { DocumentAnswerSummary } from './DocumentAnswerSummary';
import { documentAnswer } from './documentAnswer';
import type { SearchAnswerResponse } from './answerApi';

const document = { document_id: 'doc-A', version: 'v2', sha256: 'a'.repeat(64) };
const citation = (id: string, page: number, ref = document) => ({ citation_id: id, document: ref, title: '문서 A',
  page, section_path: '2. 기록', quote: '확인한 원문' });
const response = (): SearchAnswerResponse => ({ action_item_id: 'item', route: 'EVIDENCE_ANSWER', route_source: 'jev',
  answer_status: 'ANSWERED', answer_reason: null, notice: '참고용', grounded_answer: '원래 문장',
  hits: [{ document, title: '문서 A', page: 1, snippet: '원문', rank: 1, relevance_score: 1 }],
  claims: [{ statement: '승인일은 2025-07-18입니다.', citation_id: 'C1' },
    { statement: '승인일은 2025-07-18입니다.', citation_id: 'C2' },
    { statement: '적용 가능일은 2025-08-04입니다.', citation_id: 'C3' }],
  citations: [citation('C1', 2), citation('C2', 4), citation('C3', 4), citation('UNUSED', 9)] });
afterEach(cleanup);

it('deduplicates exact sentences but preserves distinct facts and every connected source', () => {
  const mapped = documentAnswer(response(), document);
  expect(mapped.map((s) => s.text)).toEqual(['승인일은 2025-07-18입니다.', '적용 가능일은 2025-08-04입니다.']);
  expect(mapped[0].citations.map((c) => c.page)).toEqual([2, 4]);
  const open = vi.fn();
  const view = render(<DocumentAnswerSummary answer={response()} document={document} onOpenCitation={open} />);
  expect(screen.getByText('전체 보기 (2문장)')).toBeTruthy();
  const details = view.container.querySelector('details')!;
  fireEvent.click(view.container.querySelector('summary')!);
  expect(details.open).toBe(true);
  expect(details.textContent).toContain('적용 가능일은 2025-08-04입니다.');
  expect(screen.getAllByRole('button', { name: /근거 열기/ })).toHaveLength(2);
  expect(screen.queryByRole('button', { name: /9페이지/ })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: /4페이지/ }));
  expect(open.mock.calls[0][0]).toMatchObject({ document, page: 4 });
});

it('shows the source as "page · actual section heading" without the document version', () => {
  render(<DocumentAnswerSummary answer={response()} document={document} onOpenCitation={vi.fn()} />);
  const source = screen.getByTestId('citation-source').textContent!.replace(/\s+/g, ' ').trim();
  expect(source).toBe('출처: 2페이지 · 2. 기록 / 4페이지 · 2. 기록');
  expect(source).not.toContain(document.version);
});

it.each(['document_id', 'version', 'sha256'] as const)('does not attach summaries to a mismatched %s', (field) => {
  const wrong = { ...document, [field]: 'other' };
  expect(documentAnswer(response(), wrong)).toEqual([]);
  const answer = response();
  answer.citations = answer.citations.map((c) => ({ ...c, document: wrong }));
  expect(documentAnswer(answer, document)).toEqual([]);
});

it.each(['DOCUMENT_SEARCH', 'NO_EVIDENCE', 'UNAVAILABLE', 'NO_CLAIMS'] as const)('leaves the card unchanged for %s', (state) => {
  const answer = response();
  if (state === 'DOCUMENT_SEARCH') answer.route = state;
  else if (state === 'NO_CLAIMS') answer.claims = [];
  else answer.answer_status = state;
  const { container } = render(<DocumentAnswerSummary answer={answer} document={document} onOpenCitation={vi.fn()} />);
  expect(container.innerHTML).toBe('');
});

it('rejects ambiguous citation IDs and missing evidence links', () => {
  const answer = response(); answer.citations.push(citation('C1', 8));
  expect(documentAnswer(answer, document)).toEqual([]);
  answer.citations = [];
  expect(documentAnswer(answer, document)).toEqual([]);
});
