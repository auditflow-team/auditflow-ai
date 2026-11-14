// Front Room 결과 기록 칸 (담당: 유수환, 2026-11-13 화면 피드백): Pass·Fail만, 기록하면 잠그고 [수정]으로 다시 고름. MOCK 모드로 실행
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { resetActorForTest, setCurrentActor } from "@/app/actor";
import { hideRoomBar } from "@/app/AppLayout";
import { ResultRecorder, isFinalResult } from "./ResultRecorder";
import { pdfViewerUrl } from "./PresentationPanel";

beforeEach(() => {
  window.localStorage.clear();
  resetActorForTest();
  // 2026-11-14 피드백: 결과 기록은 QA 서기(SCRIBE)만 → 기본 담당자(김도윤) 대신 윤재민으로 바꿔서 시험
  setCurrentActor("scribe-1/SCRIBE");
});
afterEach(cleanup);

const renderRecorder = (item: string) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ResultRecorder sessionId="s-result-test" actionItemId={item} />
    </QueryClientProvider>,
  );

describe("Front Room 결과 기록 칸", () => {
  it("대응 중 버튼·메모 칸·안내 문장이 없음", () => {
    renderRecorder("item-a");
    expect((screen.getByRole("button", { name: "Pass" }) as HTMLButtonElement).disabled).toBe(false);
    expect((screen.getByRole("button", { name: "Fail" }) as HTMLButtonElement).disabled).toBe(false);
    expect(screen.queryByRole("button", { name: "대응 중" })).toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByText(/Action Item 상태가 아닙니다/)).toBeNull();
  });

  it("Pass를 누르면 시각·사람·결과를 보여 주고 잠김 → [수정]을 눌러야 다시 고를 수 있음", async () => {
    renderRecorder("item-b");
    fireEvent.click(screen.getByRole("button", { name: "Pass" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "수정" })).toBeTruthy());
    expect((screen.getByRole("button", { name: "Pass" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Fail" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(/^\d{2}:\d{2} · /)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "수정" }));
    expect((screen.getByRole("button", { name: "Fail" }) as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Fail" }));
    await waitFor(() => expect(screen.getByRole("list", { name: "이전 기록" }).textContent).toContain("Pass"));
    expect(screen.getByRole("button", { name: "수정" })).toBeTruthy();
    expect((screen.getByRole("button", { name: "Pass" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("감사 완료 버튼 — 누르면 잠기고 결과가 '감사 완료'로 보임", async () => {
    renderRecorder("item-c");
    fireEvent.click(screen.getByRole("button", { name: "감사 완료" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "수정" })).toBeTruthy());
    expect((screen.getByRole("button", { name: "Pass" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("담당자(QA 서기 아님)는 버튼을 누를 수 없음", () => {
    setCurrentActor("val-1/ASSIGNEE");
    renderRecorder("item-d");
    expect((screen.getByRole("button", { name: "Pass" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Fail" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "감사 완료" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText("결과 기록은 QA 서기만 할 수 있습니다.")).toBeTruthy();
  });

  it("마지막 기록이 대응 중(예전 기록)이면 잠그지 않음, 감사 완료(AUDITED)면 잠금", () => {
    expect(isFinalResult({ result: "IN_FRONT_ROOM" })).toBe(false);
    expect(isFinalResult({ result: "AUDITED" })).toBe(true);
    expect(isFinalResult({ result: "FAIL", fail_severity: "MAJOR" })).toBe(true);
    expect(isFinalResult({ result: "FAIL" })).toBe(true);
    expect(isFinalResult(undefined)).toBe(false);
  });
});

describe("감사 대기 탭 화면 배치", () => {
  it("하단 Room 현황은 Command Center와 Front Room 감사 대기 탭에서만 숨김", () => {
    expect(hideRoomBar("/front-room", "?tab=present")).toBe(true);
    expect(hideRoomBar("/front-room", "?api=real&tab=present")).toBe(true);
    expect(hideRoomBar("/front-room", "")).toBe(false);
    expect(hideRoomBar("/back-room", "?tab=present")).toBe(false);
    expect(hideRoomBar("/command-center", "")).toBe(true);
  });

  it("PDF는 썸네일 칸을 접고 폭에 맞춰 엶", () => {
    expect(pdfViewerUrl("blob:http://x/1")).toBe("blob:http://x/1#navpanes=0&view=FitH");
    expect(pdfViewerUrl("blob:http://x/1#page=2")).toBe("blob:http://x/1#page=2");
  });
});
