// Render actual saved GPT -> B0 -> Jev -> Qwen HTTP responses in current QuickTop5.
// This is React/jsdom verification, not a browser session or new model experiment.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ActionItem } from "@/shared/contracts";
import type { AutoSearchResponse } from "./autoSearchApi";
import { BackRoomProvider } from "@/features/back-room-frame/BackRoomFrame";

const pdf = vi.hoisted(() => ({ resolve: vi.fn() }));
vi.mock("@/mocks", async (original) => ({ ...(await original<typeof import("@/mocks")>()), USE_MOCK: false }));
vi.mock("./answerApi", async (original) => ({ ...(await original<typeof import("./answerApi")>()), EVIDENCE_ANSWER_UI: true }));
// Other owners' precheck/PDF transport are isolated. Actual autoSearch client,
// response validation, QuickTop5, answer panel and InlinePdf remain unchanged.
vi.mock("./SearchPrecheck", () => ({ useSearchPrecheck: () => null, PrecheckBadge: () => null }));
vi.mock("@/features/pdf-viewer/internalPdfApi", () => ({ createInternalPdfResolver: () => pdf.resolve }));

const { QuickTop5 } = await import("@/features/back-room/QuickTop5");
const fixtures = JSON.parse(readFileSync(resolve(process.cwd(), "src/features/search/__fixtures__/simple-http-responses.json"), "utf8")) as
  Record<string, { response: AutoSearchResponse; item: ActionItem; source_sha256: string }>;

function mountCase(name: string) {
  const fixture = fixtures[name];
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}>
    <BackRoomProvider context={{ audit_session_id: fixture.item.audit_session_id, action_item_id: fixture.item.id,
      department_code: "VALIDATION", actor: { actor_id: fixture.item.assignee_id!, role: "ASSIGNEE", department_code: "VALIDATION" } }}>
      <QuickTop5 item={fixture.item} />
    </BackRoomProvider>
  </QueryClientProvider>);
}

function reply(name: string) {
  return { ok: true, json: async () => fixtures[name].response } as Response;
}

function capture(name: string) {
  const directory = process.env.SIMPLE_UI_EVIDENCE_DIR;
  if (!directory) return;
  mkdirSync(directory, { recursive: true });
  writeFileSync(resolve(directory, `${name}.html`),
    `<!doctype html><html lang="ko"><meta charset="utf-8"><title>React DOM evidence: ${name}</title><body>${document.body.innerHTML}</body></html>`);
}

beforeEach(() => {
  pdf.resolve.mockReset().mockImplementation(async (document) => ({ status: "allowed", document,
    source: { kind: "url", url: `${window.location.origin}/verified.pdf` } }));
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); });

describe("simple-1.1 replacement: actual API response rendering", () => {
  it.each(["ds", "dates", "stability", "absent"])("renders %s through the real autoSearch response verifier", async (name) => {
    const fetcher = vi.fn(async () => reply(name));
    vi.stubGlobal("fetch", fetcher);
    mountCase(name);
    await waitFor(() => expect(screen.getAllByRole("button", { name: "PDF 열기" })).toHaveLength(5));
    const response = fixtures[name].response;
    expect(fetcher).toHaveBeenCalledOnce();
    expect(fetcher.mock.calls[0]).toHaveLength(2);
    expect(screen.queryByRole("region", { name: "AI \uCC38\uACE0 \uB2F5\uBCC0" })).toBeNull();
    const summaries = screen.queryAllByLabelText("\uBB38\uC11C\uBCC4 \uC694\uC57D");
    expect(summaries).toHaveLength(({ ds: 0, dates: 5, stability: 3, absent: 0 } as Record<string, number>)[name]);
    if (response.answer_status === "NO_EVIDENCE") {
      expect(screen.queryAllByLabelText("\uBB38\uC11C\uBCC4 \uC694\uC57D")).toHaveLength(0);
    }
    if (response.answer_status === "ANSWERED") {
      for (const claim of response.claims) {
        const citation = response.citations.find((c) => c.citation_id === claim.citation_id)!;
        const summary = summaries.find((node) => node.getAttribute("data-document-id") === citation.document.document_id)!;
        expect(summary.textContent).toContain(claim.statement);
        expect(summary.closest("li")?.textContent).toContain(citation.title);
        // 출처 = "N페이지 · 실제 소제목"(검증된 citation 값 그대로), 소제목이 없으면 페이지만
        expect(within(summary).getByTestId("citation-source").textContent).toContain(
          citation.section_path ? `${citation.page}페이지 · ${citation.section_path}` : `${citation.page}페이지`);
        expect(summary.textContent).toContain(`${citation.page}\uD398\uC774\uC9C0`);
      }
      for (const citation of response.citations) {
        const summary = summaries.find((node) => node.getAttribute("data-document-id") === citation.document.document_id)!;
        fireEvent.click(within(summary).getAllByRole("button", { name: (label) => label.startsWith(`\uADFC\uAC70 \uC5F4\uAE30: ${citation.title} ${citation.page}\uD398\uC774\uC9C0`) })[0]);
        await waitFor(() => expect(screen.getByTitle("PDF \uC99D\uBE59").getAttribute("src")).toMatch(new RegExp(`#page=${citation.page}$`)));
        expect(pdf.resolve).toHaveBeenLastCalledWith(citation.document, expect.any(AbortSignal));
      }
    }
    expect(screen.queryByTestId("auto-search-query")).toBeNull();
    capture(name);
  });

  it("keeps loading through 129 seconds and then renders the actual EA response (virtual clock)", async () => {
    vi.useFakeTimers();
    let finish!: (response: Response) => void;
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((resolve) => { finish = resolve; })));
    mountCase("dates");
    expect(screen.getByRole("status").textContent).toContain("관련 문서를 찾는 중");
    await act(async () => { await vi.advanceTimersByTimeAsync(129_000); });
    expect(screen.getByRole("status").textContent).toContain("관련 문서를 찾는 중");
    expect(screen.queryByRole("alert")).toBeNull();
    capture("loading-129s-virtual");
    await act(async () => { finish(reply("dates")); });
    expect(screen.getAllByLabelText("\uBB38\uC11C\uBCC4 \uC694\uC57D")).toHaveLength(5);
    expect(screen.getAllByRole("button", { name: "PDF 열기" })).toHaveLength(5);
  });

  it("shows the existing generic error when transport reports a timeout", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new DOMException("Timed out", "TimeoutError"); }));
    mountCase("dates");
    expect((await screen.findByRole("alert")).textContent).toContain("관련 문서를 불러오지 못했습니다");
    expect(screen.queryByRole("region", { name: "AI 참고 답변" })).toBeNull();
    capture("transport-timeout-error");
  });

  it("aborts a pending request when the Action Item panel unmounts", () => {
    let signal: AbortSignal | undefined;
    vi.stubGlobal("fetch", vi.fn((_url: string, init: RequestInit) => {
      signal = init.signal as AbortSignal;
      return new Promise<Response>(() => {});
    }));
    const view = mountCase("dates");
    expect(signal?.aborted).toBe(false);
    view.unmount();
    expect(signal?.aborted).toBe(true);
  });
});
