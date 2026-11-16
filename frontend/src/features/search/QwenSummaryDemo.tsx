import { useState } from 'react';
import { QuickTop5 } from '@/features/back-room/QuickTop5';
import { BackRoomProvider } from '@/features/back-room-frame/BackRoomFrame';
import type { ActionItem } from '@/shared/contracts';
import type { ResolvePdf } from '@/features/pdf-viewer/PdfEvidenceViewer';
import { verifyAutoSearchResponse, type AutoSearchResponse } from './autoSearchApi';
import saved from './__fixtures__/simple-http-responses.json';

const labels = { dates: 'EA · 변경 승인일', stability: 'EA · Stability', absent: 'NO_EVIDENCE', ds: 'DS · 문서 검색' };
const cases = saved as unknown as Record<keyof typeof labels, { item: ActionItem; response: AutoSearchResponse; source_sha256: string }>;
const resolvePdf: ResolvePdf = async (document) => ({ status: 'allowed', document,
  source: { kind: 'url', url: `${window.location.origin}/saved-pdfs/${document.document_id}/${document.sha256}.pdf` } });

/** DEV + explicit opt-in + loopback only; App bypasses live layout/query hooks. */
export default function QwenSummaryDemo() {
  const [selected, setSelected] = useState<keyof typeof labels>('dates');
  const entry = cases[selected];
  const answer = verifyAutoSearchResponse(entry.response, entry.item.id, true);
  return <main className="mx-auto max-w-5xl space-y-4 p-6">
    <header className="space-y-2">
      <h1 className="text-xl font-semibold">Qwen 문서별 요약 · 실제 저장 응답 데모</h1>
      <p className="text-sm">실제 GPT → B0 → Jev → Qwen HTTP E2E 응답을 재사용합니다. 새 모델 호출·DB 조회·미리 검사·증빙 제출은 하지 않습니다.</p>
      <p className="text-xs text-muted">DEMO DATA · SIMULATION / NOT FOR REGULATORY USE · 실제 QuickTop5 컴포넌트</p>
    </header>
    <nav className="flex flex-wrap gap-2" aria-label="저장 응답 선택">
      {(Object.keys(labels) as (keyof typeof labels)[]).map((key) => <button type="button" key={key}
        className="rounded border border-line px-3 py-2 text-sm" aria-pressed={key === selected}
        onClick={() => setSelected(key)}>{labels[key]}</button>)}
    </nav>
    <p className="text-sm">Action Item: {entry.item.display_no} · {entry.item.title}</p>
    <BackRoomProvider key={selected} context={{ audit_session_id: entry.item.audit_session_id, action_item_id: entry.item.id,
      department_code: 'VALIDATION', actor: { actor_id: entry.item.assignee_id!, role: 'ASSIGNEE', department_code: 'VALIDATION' } }}>
      <QuickTop5 item={entry.item} preview={{ answer, resolvePdf }} />
    </BackRoomProvider>
    <p className="text-xs text-muted">응답 파일: http-{selected}.json · SHA-256 {entry.source_sha256}</p>
  </main>;
}
