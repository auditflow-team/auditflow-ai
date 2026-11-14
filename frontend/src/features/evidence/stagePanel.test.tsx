// Back Room 작업 창 단계별 증빙 화면 (2026-11-13 화면 피드백). MOCK 모드로 실행
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BackRoomProvider } from "@/features/back-room-frame/BackRoomFrame";
import { EvidencePanel } from "./EvidencePanel";

const SESSION = "00000000-0000-4000-8000-0000000000a1";
const ITEM = "00000000-0000-4000-8000-0000000000b1"; // MOCK A-01, COLLECTING

afterEach(cleanup);

const renderStep = (view: "evidence" | "error", onGoToError: (id: string) => void) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <BackRoomProvider context={{ audit_session_id: SESSION, department_code: "VALIDATION", action_item_id: ITEM, actor: { actor_id: "val-1", role: "ASSIGNEE", department_code: "VALIDATION" } }}>
        <EvidencePanel view={view} onGoToError={onGoToError} />
      </BackRoomProvider>
    </QueryClientProvider>,
  );

describe("작업 창 탭 (증빙 · Error)", () => {
  it("증빙 탭: 옛 단계(후보·선택·제출하고 검증·QA 탭)와 규칙 검증 상세가 없음", async () => {
    renderStep("evidence", () => {});
    await screen.findByRole("button", { name: "PDF 올리기" });
    expect(screen.queryByText(/아직 제출한 증빙이 없습니다/)).toBeNull(); // 2026-11-14: 빈 칸·안내 문구 삭제
    for (const old of ["증빙 후보", "선택한 증빙", "QA 검토", "오류 목록"]) expect(screen.queryByText(old)).toBeNull();
    expect(screen.queryByRole("button", { name: "제출하고 검증" })).toBeNull();
    expect(screen.queryByText(/규칙 버전|Rule Engine|최근 검증/)).toBeNull();
  });

  // 2026-11-14 화면 피드백: '오류 등록'(② Error 탭) → 증빙 탭의 'Error Item으로 이관'(사유 필수)으로 옮기고 이름을 바꿈
  it("증빙 탭: 사유를 7가지 중 골라 Error Item으로 이관하면 그 티켓 ID로 Error 목록 이동을 요청", async () => {
    const go = vi.fn();
    renderStep("evidence", go);
    fireEvent.click(await screen.findByRole("button", { name: "Error Item으로 이관" }));
    expect(document.querySelector("textarea")).toBeNull(); // 자유 서술 칸 없음 (ETC 옆 한 줄 칸만)
    expect((screen.getByRole("button", { name: "이관" }) as HTMLButtonElement).disabled).toBe(true); // 사유를 고르기 전에는 못 누름
    fireEvent.click(screen.getByRole("radio", { name: "누락" }));
    fireEvent.click(screen.getByRole("button", { name: "이관" }));
    await waitFor(() => expect(go).toHaveBeenCalledTimes(1));
    expect(typeof go.mock.calls[0][0]).toBe("string");
  });

  // 2026-11-14: PDF 올리기(Action Item과 같은 양식)를 맨 위로, '오류 사유 이력' → '오류 이력', 제출한 증빙 칸 없음
  it("Error 탭: PDF 올리기가 오류 이력보다 위, 제출한 증빙 칸 없음", async () => {
    renderStep("error", () => {});
    const history = await screen.findByText("오류 이력");
    const upload = screen.getByRole("button", { name: "PDF 올리기" });
    expect(upload.compareDocumentPosition(history) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.queryByText("제출한 증빙")).toBeNull();
    expect(screen.queryByRole("button", { name: "Error Item으로 이관" })).toBeNull();
  });
});
