import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import QwenSummaryDemo from './QwenSummaryDemo';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it('uses actual QuickTop5 with saved Qwen responses and never calls live APIs or enables submission', async () => {
  const fetcher = vi.fn(() => { throw new Error('Live API forbidden in saved response demo'); });
  vi.stubGlobal('fetch', fetcher);
  render(<QueryClientProvider client={new QueryClient()}><QwenSummaryDemo /></QueryClientProvider>);
  expect(screen.getByText(/DEMO DATA/)).toBeTruthy();
  expect(screen.getByRole('region', { name: '관련 문서 Top 5' })).toBeTruthy();
  expect(screen.getAllByLabelText('문서별 요약')).toHaveLength(5);
  expect(screen.getAllByRole('button', { name: '제출' }).every((button) => (button as HTMLButtonElement).disabled)).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: 'NO_EVIDENCE' }));
  await waitFor(() => expect(screen.queryAllByLabelText('문서별 요약')).toHaveLength(0));
  expect(screen.getByText(/근거를 찾지 못해/)).toBeTruthy();
  expect(screen.getAllByRole('button', { name: 'PDF 열기' })).toHaveLength(5);
  fireEvent.click(screen.getByRole('button', { name: 'DS · 문서 검색' }));
  expect(screen.getAllByRole('button', { name: 'PDF 열기' })).toHaveLength(5);
  expect(screen.queryByText(/근거를 찾지 못해/)).toBeNull();
  expect(fetcher).not.toHaveBeenCalled();
});
