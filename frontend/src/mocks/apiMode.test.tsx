// 실제 API / MOCK 전환 테스트 (담당: 유수환). USE_MOCK은 페이지를 불러올 때 한 번 정해지므로 모듈을 다시 읽어 확인합니다.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

async function loadUseMock(search = ""): Promise<boolean> {
  window.history.replaceState(null, "", `/${search}`);
  vi.resetModules();
  return (await import("./index")).USE_MOCK;
}

beforeEach(() => window.localStorage.clear());
afterEach(() => {
  window.history.replaceState(null, "", "/");
  vi.unstubAllEnvs();
});

describe("API mode", () => {
  it("defaults to MOCK so other screens and tests are unchanged", async () => {
    expect(await loadUseMock()).toBe(true);
  });

  it("switches with ?api=real and remembers it until ?api=mock", async () => {
    expect(await loadUseMock("?api=real")).toBe(false);
    expect(await loadUseMock()).toBe(false); // 주소에 없어도 저장값 사용
    expect(await loadUseMock("?api=mock")).toBe(true);
    expect(await loadUseMock()).toBe(true);
  });

  it("ignores unknown values", async () => {
    expect(await loadUseMock("?api=prod")).toBe(true);
  });

  it("can be turned off at build time with VITE_USE_MOCK=false", async () => {
    vi.stubEnv("VITE_USE_MOCK", "false");
    expect(await loadUseMock()).toBe(false);
  });

  it("real mode drops the pre-made MOCK request id from chat messages", async () => {
    window.localStorage.setItem("auditflow.apiMode", "real");
    vi.resetModules();
    const { mockServer } = await import("./server.mock");
    const messages = await mockServer.listMessages();
    expect(messages.every((m) => !m.audit_request_id)).toBe(true);
    mockServer.linkMessage(messages[0].id, "req-1", null);
    expect((await mockServer.listMessages())[0].audit_request_id).toBe("req-1");
  });
});
