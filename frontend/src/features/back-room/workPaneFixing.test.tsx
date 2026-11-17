// 보완 중이면 Action Item [증빙] 탭에 관련 문서 Top 5를 보이지 않음 (2026-11-17 결정 A안). MOCK 모드
// 보완은 사람이 Error Item에서 오류 이력을 보고 PDF로 합니다 — Top 5 재추천 없음
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ActorContext } from "@/shared/contracts";
import { MOCK_ACTION_ITEMS } from "@/mocks";
import { BackRoomProvider } from "@/features/back-room-frame/BackRoomFrame";
import { WorkPane } from "./WorkPane";

const ITEM = MOCK_ACTION_ITEMS.find((i) => i.id === "00000000-0000-4000-8000-0000000000b1")!; // A-01, COLLECTING
const ME: ActorContext = { actor_id: "val-1", role: "ASSIGNEE", department_code: "VALIDATION" };

afterEach(cleanup);

const renderPane = (fixing: boolean, onGoToError = vi.fn()) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <BackRoomProvider context={{ audit_session_id: ITEM.audit_session_id, department_code: "VALIDATION", action_item_id: ITEM.id, actor: ME }}>
        <WorkPane item={ITEM} error={null} source="items" people={[]} me={ME} onClose={() => {}} onReassign={() => {}}
          onGoToError={onGoToError} fixing={fixing} fixTicketId={fixing ? "t-1" : null} />
      </BackRoomProvider>
    </QueryClientProvider>,
  );

describe("[증빙] 탭의 관련 문서 Top 5", () => {
  it("배정 완료(보완 아님)이면 Top 5를 보여 줌", async () => {
    renderPane(false);
    expect(await screen.findByRole("heading", { name: "관련 문서 Top 5" })).toBeTruthy();
  });

  it("보완 중이면 Top 5 대신 안내, [Error Item에서 보완]은 그 건의 오류로 이동", async () => {
    const go = vi.fn();
    renderPane(true, go);
    fireEvent.click(await screen.findByRole("button", { name: "Error Item에서 보완" }));
    expect(go).toHaveBeenCalledWith("t-1");
    expect(screen.queryByRole("heading", { name: "관련 문서 Top 5" })).toBeNull();
    expect(screen.queryByRole("region", { name: "관련 문서 Top 5" })).toBeNull();
  });
});
