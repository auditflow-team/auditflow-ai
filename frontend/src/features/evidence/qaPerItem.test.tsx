// 건별 QA 승인 (2026-11-16): QA 검토 패널이 문서 공개 승인이 아니라 그 건의 QA 승인 기록(qa_approved)으로 판단하는지. MOCK 모드
// 별도 파일: MOCK 상태가 파일 안에서 이어지므로 다른 시험이 쓴 A-01·A-02와 섞이지 않게 함
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ActorContext } from "@/shared/contracts";
import { BackRoomProvider } from "@/features/back-room-frame/BackRoomFrame";
import { EvidencePanel } from "./EvidencePanel";
import * as api from "./api";

const SESSION = "00000000-0000-4000-8000-000000000001";
const ASSIGNEE: ActorContext = { actor_id: "val-1", role: "ASSIGNEE", department_code: "VALIDATION" };
const REVIEWER: ActorContext = { actor_id: "qa-1", role: "REVIEWER", department_code: "QA" };
const QA: ActorContext = { actor_id: "head-1", role: "QA", department_code: "QA" };

afterEach(cleanup);

describe("건별 QA 승인 (2026-11-16, 테스터1 시나리오 8-4에서 발견)", () => {
  // 다른 건의 QA 승인으로 문서가 공개 승인돼도, 이 건은 QA가 직접 승인하기 전까지 'QA 승인됨'이 아니고 버튼이 켜져 있어야 함
  it("문서가 이미 공개 승인돼도 이 건의 QA 승인 기록이 없으면 결정할 수 있음", async () => {
    const other = "00000000-0000-4000-8000-0000000000b1"; // MOCK A-01
    await api.uploadEvidence(other, new File(["%PDF-1.4"], "공유 보고서.pdf"), ASSIGNEE);
    await api.submitEvidence(other, (await api.getEvidence(other)).row_version, ASSIGNEE);
    await api.qaDecision(other, "APPROVE", REVIEWER); // 감사 대기(QA 검토)
    const [doc] = (await api.getEvidence(other)).selections.filter((s) => s.status === "SUBMITTED").map((s) => s.document);
    await api.approveRelease(SESSION, doc, QA); // 다른 경로로 문서만 공개 승인된 상태 (같은 문서를 다른 건이 QA 승인한 경우와 같음)

    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <BackRoomProvider context={{ audit_session_id: SESSION, department_code: "VALIDATION", action_item_id: other, actor: QA }}>
          <EvidencePanel view="qa" />
        </BackRoomProvider>
      </QueryClientProvider>,
    );
    await screen.findByText(/책임자 확인을 마쳤습니다/);
    expect(screen.queryByText(/QA 승인됨/)).toBeNull();
    expect((screen.getByRole("button", { name: "Error Item으로 이관" }) as HTMLButtonElement).disabled).toBe(false);
    expect((screen.getByRole("button", { name: "제출" }) as HTMLButtonElement).disabled).toBe(false);
  });
});
