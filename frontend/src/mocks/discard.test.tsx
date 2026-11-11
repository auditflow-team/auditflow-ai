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
});
