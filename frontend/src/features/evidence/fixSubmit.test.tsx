// 보완 중 [제출] (2026-11-16, 테스터1 시나리오 F3): 책임자가 반려한 건을 담당자가 Action Item [증빙] 탭에서 제출해도
// Error 탭과 똑같이 반려 오류를 '수정 완료(RECHECK)'로 바꾸고 책임자 검토로 넘어가야 함. MOCK 모드
// 별도 파일: MOCK 상태가 파일 안에서 이어지므로 다른 시험이 쓴 A-01·A-02와 섞이지 않게 함
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ActorContext } from "@/shared/contracts";
import { BackRoomProvider } from "@/features/back-room-frame/BackRoomFrame";
import { EvidencePanel, type EvidenceView } from "./EvidencePanel";
import * as api from "./api";

const SESSION = "00000000-0000-4000-8000-000000000001";
const ASSIGNEE: ActorContext = { actor_id: "val-1", role: "ASSIGNEE", department_code: "VALIDATION" };
const REVIEWER: ActorContext = { actor_id: "qa-1", role: "REVIEWER", department_code: "QA" };

afterEach(cleanup);

const renderAs = (itemId: string, view: EvidenceView) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <BackRoomProvider context={{ audit_session_id: SESSION, department_code: "VALIDATION", action_item_id: itemId, actor: ASSIGNEE }}>
        <EvidencePanel view={view} />
      </BackRoomProvider>
    </QueryClientProvider>,
  );

async function rejectedByReviewer(itemId: string) {
  await api.uploadEvidence(itemId, new File(["%PDF-1.4"], "보고서.pdf"), ASSIGNEE);
  await api.submitEvidence(itemId, (await api.getEvidence(itemId)).row_version, ASSIGNEE);
  await api.qaDecision(itemId, "REJECT", REVIEWER, "누락"); // 책임자 반려 → 보완 중 + 사람이 만든 오류(수정 중)
  expect((await api.getEvidence(itemId)).status).toBe("COLLECTING");
}

const humanTickets = async (itemId: string) =>
  (await api.listTickets(SESSION, false)).items.filter((t) => t.action_item_id === itemId && t.error_code === "OTHER");

describe("보완 중 [제출] — 어느 탭에서 눌러도 같은 결과", () => {
  it("Action Item [증빙] 탭에서 제출해도 반려 오류가 '수정 완료'가 되고 책임자 검토로 넘어감", async () => {
    const item = "00000000-0000-4000-8000-0000000000b1"; // MOCK A-01
    await rejectedByReviewer(item);

    renderAs(item, "evidence");
    const send = await screen.findByRole("button", { name: "제출" });
    await waitFor(() => expect((send as HTMLButtonElement).disabled).toBe(false)); // 고른 문서가 남아 있어 다시 올리지 않아도 됨
    fireEvent.click(send);
    await screen.findByText(/제출했습니다/, undefined, { timeout: 4000 });

    expect((await api.getEvidence(item)).status).toBe("QA_REVIEW");
    expect((await humanTickets(item)).map((t) => t.status)).toEqual(["RECHECK"]);
  });

  it("Error 탭 제출은 예전과 같음", async () => {
    const item = "00000000-0000-4000-8000-0000000000b2"; // MOCK A-02
    await rejectedByReviewer(item);

    renderAs(item, "error");
    const send = await screen.findByRole("button", { name: "제출" });
    await waitFor(() => expect((send as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(send);
    await screen.findByText(/제출했습니다/, undefined, { timeout: 4000 });

    expect((await api.getEvidence(item)).status).toBe("QA_REVIEW");
    expect((await humanTickets(item)).map((t) => t.status)).toEqual(["RECHECK"]);
  });
});
