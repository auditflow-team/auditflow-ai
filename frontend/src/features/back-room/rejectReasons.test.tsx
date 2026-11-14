// 책임자 반려 사유 고르기 (담당: 유수환, 2026-11-13 화면 피드백)
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { REJECT_REASONS, rejectReasonLabel, rejectReasonText } from "./rejectReasons";
import { RejectReasonDialog } from "./RejectReasonDialog";
import { buildErrorRows, type TicketLike } from "./logic";

afterEach(cleanup);

describe("반려 사유 7가지", () => {
  it("공개 제한 대신 DI 위반, ETC는 마지막", () => {
    expect(REJECT_REASONS).toEqual(["누락", "구버전", "범위 불일치", "미승인", "DI 위반", "확인 필요", "ETC"]);
    expect(REJECT_REASONS).not.toContain("공개 제한");
  });

  it("고른 이름을 그대로 보내고, ETC는 적은 사유가 있어야 보냄", () => {
    expect(rejectReasonText("DI 위반", "무시됨")).toBe("DI 위반");
    expect(rejectReasonText("ETC", "  서명 누락 ")).toBe("ETC: 서명 누락");
    expect(rejectReasonText("ETC", "   ")).toBeNull();
  });

  it("저장된 문장 → 사유 이름 (예전 자유 입력·ETC 문장은 ETC)", () => {
    expect(rejectReasonLabel("구버전")).toBe("구버전");
    expect(rejectReasonLabel("ETC: 서명 누락")).toBe("ETC");
    expect(rejectReasonLabel("기간 6개월 ≠ 12개월")).toBe("ETC");
    expect(rejectReasonLabel(null)).toBe("ETC");
  });
});

describe("Back Room Error 목록 사유 칸", () => {
  const t = (id: string, over: Partial<TicketLike>): TicketLike => ({
    id, action_item_id: id, error_code: "OTHER", severity: "BLOCKING", status: "OPEN", message: "", created_at: `2026-11-13T01:0${id}:00Z`,
    created_stage: "REVIEWER", created_by: "qa-1", ticket_reason: null, ...over,
  });

  it("사람이 만든 티켓(책임자 반려·담당자 오류 등록)은 고른 사유, 규칙 검증은 그대로", () => {
    const rows = buildErrorRows(
      [
        t("1", { ticket_reason: "DI 위반" }),
        t("2", { ticket_reason: "ETC: 서명 누락" }),
        t("3", { created_stage: "ASSIGNEE", created_by: "val-1", ticket_reason: "구버전" }),
        t("4", { error_code: "RESTRICTED", created_stage: null, created_by: null }),
      ],
      [],
    );
    expect(rows.map((r) => [r.ticket.id, r.reason])).toEqual([["1", "DI 위반"], ["2", "ETC"], ["3", "구버전"], ["4", "공개 제한"]]);
    expect(rows[1].detail).toBe("ETC: 서명 누락");
  });
});

describe("반려 사유 창", () => {
  it("하나만 고를 수 있고, ETC는 사유를 적어야 반려 버튼이 켜짐", () => {
    const onConfirm = vi.fn();
    render(<RejectReasonDialog title="A-02 Stability Test" onConfirm={onConfirm} onClose={() => {}} />);
    const reject = screen.getByRole("button", { name: "반려" });
    expect((reject as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByLabelText("공개 제한")).toBeNull();

    fireEvent.click(screen.getByRole("radio", { name: "구버전" }));
    fireEvent.click(screen.getByRole("radio", { name: /DI 위반/ }));
    expect(screen.getAllByRole("radio").filter((r) => (r as HTMLInputElement).checked)).toHaveLength(1);

    fireEvent.click(screen.getByRole("radio", { name: /ETC/ }));
    expect((reject as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText("ETC 사유"), { target: { value: "서명 누락" } });
    fireEvent.click(reject);
    expect(onConfirm).toHaveBeenCalledWith("ETC: 서명 누락");
  });
});
