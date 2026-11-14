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

describe("작업 창 단계 탭 (① 증빙 ② Error)", () => {
  it("증빙 탭: 옛 단계(후보·선택·제출하고 검증·QA 탭)와 규칙 검증 상세가 없음", async () => {
    renderStep("evidence", () => {});
    await screen.findByText("제출한 증빙");
    for (const old of ["증빙 후보", "선택한 증빙", "QA 검토", "오류 목록"]) expect(screen.queryByText(old)).toBeNull();
    expect(screen.queryByRole("button", { name: "제출하고 검증" })).toBeNull();
    expect(screen.queryByText(/규칙 버전|Rule Engine|최근 검증/)).toBeNull();
  });

  it("Error 탭: 사유를 7가지 중 골라 등록하면 그 티켓 ID로 Error 목록 이동을 요청", async () => {
    const go = vi.fn();
    renderStep("error", go);
    fireEvent.click(await screen.findByRole("button", { name: "오류 등록" }));
    expect(document.querySelector("textarea")).toBeNull(); // 자유 서술 칸 없음 (ETC 옆 한 줄 칸만)
    fireEvent.click(screen.getByRole("radio", { name: "누락" }));
    fireEvent.click(screen.getByRole("button", { name: "등록" }));
    await waitFor(() => expect(go).toHaveBeenCalledTimes(1));
    expect(typeof go.mock.calls[0][0]).toBe("string");
  });
});
