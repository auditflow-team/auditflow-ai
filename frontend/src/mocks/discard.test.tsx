import { describe, expect, it } from "vitest";
import { MOCK_REQUEST_ID } from "@/mocks";
import { mockServer } from "./server.mock";

describe("[MOCK] 확인 대기 Action Item 삭제", () => {
  it("DRAFT는 지워지고 목록에서 빠짐", async () => {
    const item = await mockServer.addManualActionItem(MOCK_REQUEST_ID);
    await mockServer.discardActionItem(item.id);
    const items = await mockServer.listActionItems();
    expect(items.some((i) => i.id === item.id)).toBe(false);
  });

  it("확인한 뒤(ASSIGNED 등)에는 삭제할 수 없음", async () => {
    const items = await mockServer.listActionItems();
    const notDraft = items.find((i) => i.status !== "DRAFT");
    expect(notDraft).toBeTruthy();
    expect(() => mockServer.discardActionItem(notDraft!.id)).toThrow();
  });

  it("그 요청의 Action Item이 모두 지워지면 대화 메시지는 '요청 등록 전'으로 돌아감", async () => {
    const m = await mockServer.sendMessage("L-2507 교정 기록 보여주세요", "A");
    const auditor = (await mockServer.listAuditors())[0];
    const res = await mockServer.createAuditRequest(m.id, auditor.auditor_id);
    const mine = (await mockServer.listActionItems()).filter((i) => i.audit_request_id === res.audit_request_id);
    for (const i of mine) await mockServer.discardActionItem(i.id);
    const after = (await mockServer.listMessages()).find((x) => x.id === m.id);
    expect(after?.audit_request_id).toBeUndefined();
    expect(after?.auditor_code).toBe("A");
  });
});
