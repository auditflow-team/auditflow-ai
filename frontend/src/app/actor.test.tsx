// 시연용 역할 전환 테스트 (담당: 유수환)
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { DEMO_ACTORS, actorHeaders, getCurrentActor, jsonActorHeaders, resetActorForTest, setCurrentActor } from "./actor";
import { DemoNotice, RoleSwitcher } from "./RoleSwitcher";

// contracts §1 역할 값 (ADMIN은 MVP에서 쓰지 않음)
const CONTRACT_ROLES = ["SCRIBE", "BACK_ROOM_LEAD", "ASSIGNEE", "REVIEWER", "QA", "SCHEDULER", "QA_HEAD"];

beforeEach(() => {
  window.localStorage.clear();
  resetActorForTest();
});
afterEach(cleanup);

describe("demo actor options", () => {
  it("are the 7 agreed choices + 2 assignees for reassignment (2026-11-09), with contract role values and no temporary user", () => {
    expect(DEMO_ACTORS.map((o) => o.key)).toEqual([
      "scribe-1/SCRIBE", "val-1/ASSIGNEE", "val-2/ASSIGNEE", "qa-2/ASSIGNEE", "qa-1/REVIEWER", "head-1/QA",
      "lead-1/BACK_ROOM_LEAD", "lead-1/SCHEDULER", "head-1/QA_HEAD",
    ]);
    for (const { actor } of DEMO_ACTORS) {
      expect(CONTRACT_ROLES).toContain(actor.role);
      expect(actor.actor_id).not.toBe("demo-user");
    }
  });

  it("keeps QA final review on a different person from the reviewer", () => {
    const person = (role: string) => DEMO_ACTORS.find((o) => o.actor.role === role)!.actor.actor_id;
    expect(person("QA")).not.toBe(person("REVIEWER"));
    expect(person("QA")).not.toBe(person("ASSIGNEE"));
    expect(person("BACK_ROOM_LEAD")).not.toBe(person("REVIEWER"));
  });
});

describe("current actor", () => {
  it("defaults to the main demo assignee", () => {
    expect(getCurrentActor()).toEqual({ actor_id: "val-1", role: "ASSIGNEE", department_code: "VALIDATION" });
  });

  it("changes, persists and ignores unknown keys", () => {
    setCurrentActor("head-1/QA");
    expect(getCurrentActor().actor_id).toBe("head-1");
    setCurrentActor("admin-1/ADMIN");
    expect(getCurrentActor().role).toBe("QA");
    resetActorForTest(); // 새로고침처럼 저장값에서 다시 읽음
    expect(getCurrentActor()).toMatchObject({ actor_id: "head-1", role: "QA" });
  });

  it("falls back to the default when the saved value is unknown", () => {
    window.localStorage.setItem("auditflow.demoActor", "demo-user/TBD");
    resetActorForTest();
    expect(getCurrentActor().actor_id).toBe("val-1");
  });

  it("builds actor headers, and JSON headers keep Content-Type", () => {
    expect(actorHeaders()).toEqual({ "X-Actor-Id": "val-1", "X-Actor-Role": "ASSIGNEE", "X-Actor-Department": "VALIDATION" });
    expect(jsonActorHeaders()["Content-Type"]).toBe("application/json");
    expect(actorHeaders({ actor_id: "x", role: "QA", department_code: null })).toEqual({ "X-Actor-Id": "x", "X-Actor-Role": "QA" });
  });
});

describe("RoleSwitcher", () => {
  it("shows the simulation notice and switches the actor", () => {
    // 2026-11-14: 프로필(선택기)은 사이드바 위, "실제 로그인 아님" 표시는 사이드바 아래로 나뉨 — 사이드바처럼 함께 그림
    render(
      <>
        <RoleSwitcher />
        <DemoNotice />
      </>,
    );
    expect(screen.getByText("시연용 역할 전환 — 실제 로그인 아님")).toBeTruthy();
    const select = screen.getByLabelText("지금 행동하는 사람") as HTMLSelectElement;
    expect(select.value).toBe("val-1/ASSIGNEE");
    fireEvent.change(select, { target: { value: "qa-1/REVIEWER" } });
    expect(select.value).toBe("qa-1/REVIEWER");
    expect(getCurrentActor()).toMatchObject({ actor_id: "qa-1", role: "REVIEWER" });
  });
});
