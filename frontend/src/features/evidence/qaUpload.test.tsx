// PDF 올리기 → 책임자 승인 → QA 검토(승인 / Fail → 담당자 보완) — 2026-11-13 ADR-018. MOCK 모드로 실행
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ActorContext } from "@/shared/contracts";
import { BackRoomProvider } from "@/features/back-room-frame/BackRoomFrame";
import { stageOf } from "@/features/action-items/stage";
import { EvidencePanel, type EvidenceView } from "./EvidencePanel";
import * as api from "./api";

const SESSION = "00000000-0000-4000-8000-000000000001";
const ITEM = "00000000-0000-4000-8000-0000000000b2"; // MOCK A-02, ASSIGNED
const ASSIGNEE: ActorContext = { actor_id: "val-1", role: "ASSIGNEE", department_code: "VALIDATION" };
const REVIEWER: ActorContext = { actor_id: "qa-1", role: "REVIEWER", department_code: "QA" };
const QA: ActorContext = { actor_id: "head-1", role: "QA", department_code: "QA" };

afterEach(cleanup);

const renderStep = (view: EvidenceView, actor: ActorContext) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <BackRoomProvider context={{ audit_session_id: SESSION, department_code: "VALIDATION", action_item_id: ITEM, actor }}>
        <EvidencePanel view={view} />
      </BackRoomProvider>
    </QueryClientProvider>,
  );

describe("화면 단계 이름", () => {
  // 2026-11-14 결정: [제출]해야 검토 중. 제출 전은 배정 완료, 열린 BLOCKING 오류가 있으면 보완 중
  it("배정 완료 → (보완 중) → 검토 중 → QA 검토 → 일정 수립 중 → 감사 대기 중 → Pass/Fail", () => {
    expect(stageOf({ status: "ASSIGNED" })).toBe("배정 완료");
    expect(stageOf({ status: "COLLECTING" })).toBe("배정 완료");
    expect(stageOf({ status: "COLLECTING" }, undefined, true)).toBe("보완 중");
    expect(["SUBMITTED", "QA_REVIEW"].map((status) => stageOf({ status: status as "SUBMITTED" }))).toEqual(["검토 중", "검토 중"]);
    expect(stageOf({ status: "AUDIT_READY", qa_approved: false })).toBe("QA 검토");
    expect(stageOf({ status: "AUDIT_READY", qa_approved: true, scheduled: false })).toBe("일정 수립 중");
    expect(stageOf({ status: "AUDIT_READY", qa_approved: true, scheduled: true })).toBe("감사 대기 중");
    expect(stageOf({ status: "AUDIT_READY", qa_approved: true, scheduled: true }, "FAIL")).toBe("Fail");
  });
});

describe("PDF 올리기 → QA 검토", () => {
  // 2026-11-14: [PDF 올리기]는 붙이기만, 옆 [제출]로 책임자 검토에 보냄
  it("PDF만 받고, 올린 뒤 [제출]을 누르면 책임자 검토로 감", async () => {
    renderStep("evidence", ASSIGNEE);
    const input = (await screen.findByLabelText("PDF 파일 고르기")) as HTMLInputElement;
    fireEvent.change(input, { target: { files: [new File(["x"], "메모.txt", { type: "text/plain" })] } });
    expect(await screen.findByText("PDF 파일만 올릴 수 있습니다.")).toBeTruthy();

    fireEvent.change(input, { target: { files: [new File(["%PDF-1.4"], "안정성 보고서.pdf", { type: "application/pdf" })] } });
    await screen.findByText(/파일을 올렸습니다/, undefined, { timeout: 4000 });
    expect((await api.getEvidence(ITEM)).status).toBe("COLLECTING"); // 올리기만 해서는 제출 안 됨
    const send = screen.getByRole("button", { name: "제출" });
    await waitFor(() => expect((send as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(send);
    await screen.findByText(/제출했습니다/, undefined, { timeout: 4000 });
    expect((await api.getEvidence(ITEM)).status).toBe("QA_REVIEW");
  });

  // QA 검토: 한 줄 오른쪽 [제출] [Error Item으로 이관], 한 번만 고름. QA가 아니면 꺼짐
  it("QA만 제출(QA 승인) — 한 번 고르면 두 버튼 모두 꺼짐", async () => {
    await api.qaDecision(ITEM, "APPROVE", REVIEWER); // 책임자 승인 → 감사 대기(QA 검토)

    renderStep("qa", ASSIGNEE);
    await screen.findByText(/QA 역할만 제출·Error Item 이관을 할 수 있습니다/);
    expect((screen.getByRole("button", { name: "제출" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Error Item으로 이관" }) as HTMLButtonElement).disabled).toBe(true);
    cleanup();

    renderStep("qa", QA);
    fireEvent.click(await screen.findByRole("button", { name: "제출" }));
    await screen.findByText(/QA 승인됨/);
    expect((screen.getByRole("button", { name: "제출" }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Error Item으로 이관" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("QA의 Error Item 이관은 최종 Fail이 아니라 담당자 보완으로 돌아감", async () => {
    const other = "00000000-0000-4000-8000-0000000000b1"; // MOCK A-01, COLLECTING
    await api.uploadEvidence(other, new File(["%PDF-1.4"], "검증 보고서.pdf"), ASSIGNEE);
    await api.submitEvidence(other, (await api.getEvidence(other)).row_version, ASSIGNEE);
    await api.qaDecision(other, "APPROVE", REVIEWER);

    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <BackRoomProvider context={{ audit_session_id: SESSION, department_code: "VALIDATION", action_item_id: other, actor: QA }}>
          <EvidencePanel view="qa" />
        </BackRoomProvider>
      </QueryClientProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Error Item으로 이관" }));
    fireEvent.click(screen.getByRole("radio", { name: "누락" }));
    fireEvent.click(screen.getByRole("button", { name: "이관" }));
    await waitFor(async () => expect((await api.getEvidence(other)).status).toBe("COLLECTING"));
    const mine = (await api.listTickets(SESSION, true)).items.filter((t) => t.action_item_id === other);
    expect(mine.map((t) => [t.created_stage, t.status, t.ticket_reason])).toEqual([["QA", "FIX_IN_PROGRESS", "누락"]]);
  });
});

describe("업로드 문서 표시 (2026-11-14)", () => {
  it("올린 PDF는 제목 앞에 [업로드 문서]", async () => {
    const id = "00000000-0000-4000-8000-0000000000b1";
    await api.uploadEvidence(id, new File(["%PDF-1.4"], "자체 점검표.pdf"), ASSIGNEE); // MOCK A-01은 이 파일에서 늘 COLLECTING
    const mine = (await api.getEvidence(id)).selections.find((s) => s.title?.endsWith("자체 점검표"));
    expect(mine?.title).toBe("[업로드 문서] 자체 점검표");
  });
});
