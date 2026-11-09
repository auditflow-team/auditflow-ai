import { describe, expect, it } from "vitest";
import type { ActorContext } from "@/shared/contracts";
import { MOCK_AUDIT_EVENTS, MOCK_ITEM_PEOPLE } from "./mock";
import { notificationsFor, type AuditEvent } from "./rules";

const me = (actor_id: string, role: string): ActorContext => ({ actor_id, role, department_code: "QA" });
const titles = (a: ActorContext) => notificationsFor(MOCK_AUDIT_EVENTS, a, MOCK_ITEM_PEOPLE).map((n) => n.title);

describe("notificationsFor — 2026-11-06 알림 목록 1~7, 2026-11-09 8번", () => {
  it("1. 초안 생성 → Back Room Lead", () => {
    expect(titles(me("lead-1", "BACK_ROOM_LEAD"))).toContain("감사관 요청으로 Action Item 초안이 생겼습니다 — 확인해 주세요");
    expect(titles(me("scribe-1", "SCRIBE"))).toEqual([]); // 본인이 한 행동·다른 역할은 받지 않음
  });

  it("2·4·6·7. 담당자는 배정·Error·일정 확정·시간 알림을 받음", () => {
    const t = titles(me("val-1", "ASSIGNEE"));
    expect(t).toContain("A-01 담당으로 배정됐습니다 — 문서를 준비해 주세요");
    expect(t).toContain("A-01 Error (WRONG_VERSION) — 보완해 주세요");
    expect(t).toContain("A-01 Front Room 일정이 확정됐습니다");
    expect(t).toContain("A-01 Front Room 시작 30분 전입니다");
    expect(t.some((x) => x.startsWith("A-03"))).toBe(false); // 다른 사람 건은 안 받음
  });

  it("3. 제출 → 그 건의 책임자 (같은 사람이라도 역할이 책임자일 때만)", () => {
    expect(titles(me("qa-1", "REVIEWER"))).toContain("A-01 증빙이 제출됐습니다 — 검토해 주세요");
    expect(titles(me("qa-1", "QA"))).not.toContain("A-01 증빙이 제출됐습니다 — 검토해 주세요");
  });

  it("5. 감사 대기 → 일정 담당자와 QA, 문구가 다름", () => {
    expect(titles(me("lead-1", "SCHEDULER"))).toContain("A-01 감사 대기 — 일정에 배치해 주세요");
    expect(titles(me("head-1", "QA"))).toContain("A-01 감사 대기 — 공개 승인이 필요합니다");
  });

  it("사람이 만든 OTHER 티켓은 반려 사유를 보여 줌, 추출 실패는 알리지 않음", () => {
    const extra: AuditEvent[] = [
      { ...MOCK_AUDIT_EVENTS[4], id: "x1", actor: { actor_id: "qa-1", role: "REVIEWER", department_code: "QA" }, payload: { action_item_id: MOCK_ITEM_PEOPLE[0].id, error_code: "OTHER", reason: "시험 기간이 다름" } },
      { ...MOCK_AUDIT_EVENTS[0], id: "x2", payload: { status: "FAILED" } },
    ];
    expect(notificationsFor(extra, me("val-1", "ASSIGNEE"), MOCK_ITEM_PEOPLE)[0].title).toBe("A-01 반려: 시험 기간이 다름");
    expect(notificationsFor(extra, me("lead-1", "BACK_ROOM_LEAD"), MOCK_ITEM_PEOPLE)).toEqual([]);
  });

  it("8. 담당자 변경 → 새 담당자와 Back Room Lead (이름으로 표시)", () => {
    const names = new Map([["val-1", "김도윤"], ["val-2", "정하은"], ["qa-1", "이서연"], ["head-1", "최현우"]]);
    const of = (a: ActorContext) => notificationsFor(MOCK_AUDIT_EVENTS, a, MOCK_ITEM_PEOPLE, names).map((n) => n.title);
    expect(of(me("val-1", "ASSIGNEE"))).toContain("A-02 담당으로 바뀌었습니다 — 문서를 준비해 주세요 (사유: Stability는 김도윤 담당)");
    expect(of(me("lead-1", "BACK_ROOM_LEAD"))).toContain("A-02 담당자가 정하은 → 김도윤(으)로 바뀌었습니다 (사유: Stability는 김도윤 담당)");
    expect(of(me("val-2", "ASSIGNEE")).some((t) => t.startsWith("A-02 담당"))).toBe(false); // 넘긴 본인은 받지 않음
    expect(of(me("qa-1", "REVIEWER")).some((t) => t.includes("바뀌었습니다"))).toBe(false); // 그 밖의 사람은 받지 않음

    // 책임자만 다시 지정은 Back Room Lead 본인이 하므로 Lead에게는 안 가고, 담당자는 그대로라 "담당으로 바뀜"도 안 감
    const reviewerOnly: AuditEvent = {
      ...MOCK_AUDIT_EVENTS.find((e) => e.event_type === "ASSIGNEE_CHANGED")!,
      id: "x3",
      actor: { actor_id: "lead-1", role: "BACK_ROOM_LEAD", department_code: "QA" },
      payload: { before: { assignee_id: "val-1", reviewer_id: "qa-1" }, after: { assignee_id: "val-1", reviewer_id: "head-1" }, reason: "책임자 비활성", trigger: "INACTIVE_REASSIGN" },
    };
    expect(notificationsFor([reviewerOnly], me("val-1", "ASSIGNEE"), MOCK_ITEM_PEOPLE, names)).toEqual([]);
    expect(notificationsFor([reviewerOnly], me("lead-1", "BACK_ROOM_LEAD"), MOCK_ITEM_PEOPLE, names)).toEqual([]);
  });

  it("이름 목록이 없으면 ID 그대로 보여 줌", () => {
    const t = notificationsFor(MOCK_AUDIT_EVENTS, me("lead-1", "BACK_ROOM_LEAD"), MOCK_ITEM_PEOPLE).map((n) => n.title);
    expect(t).toContain("A-02 담당자가 val-2 → val-1(으)로 바뀌었습니다 (사유: Stability는 김도윤 담당)");
  });

  it("최신순 정렬", () => {
    const list = notificationsFor(MOCK_AUDIT_EVENTS, me("val-1", "ASSIGNEE"), MOCK_ITEM_PEOPLE);
    const times = list.map((n) => n.occurred_at);
    expect([...times].sort().reverse()).toEqual(times);
  });
});
