// 공개 승인 조건 A → QA 화면 "열린 티켓 보기" 바로가기 (contracts §3.2, 2026-11-11). 작성: 유수환 (신예림 요청)
import { describe, expect, it } from "vitest";
import { ApiError } from "@/shared/api/client";
import { openBlockingTicketIds } from "./EvidencePanel";
import { evidenceMock } from "./mock";

const SESSION = "00000000-0000-4000-8000-0000000000a1";
const ITEM = "00000000-0000-4000-8000-0000000000b1"; // A-01, COLLECTING
const REF = { document_id: "00000000-0000-4000-8000-00000000d039", version: "v1.0", sha256: "a".repeat(64) };

describe("openBlockingTicketIds", () => {
  it("reads ticket ids only from the OPEN_BLOCKING_TICKETS 409", () => {
    const blocked = new ApiError(409, "INVALID_STATE_TRANSITION", "m", null, { reason: "OPEN_BLOCKING_TICKETS", error_ticket_ids: ["t1", "t2"] });
    expect(openBlockingTicketIds(blocked)).toEqual(["t1", "t2"]);
    expect(openBlockingTicketIds(new ApiError(409, "INVALID_STATE_TRANSITION", "m", null, { reason: "AUDIT_SESSION_CLOSED" }))).toBeNull();
    expect(openBlockingTicketIds(new ApiError(409, "INVALID_STATE_TRANSITION", "m", null))).toBeNull(); // details 없는 예전 호출
    expect(openBlockingTicketIds(new Error("x"))).toBeNull();
    expect(openBlockingTicketIds(null)).toBeNull();
  });
});

describe("MOCK approveRelease (condition A)", () => {
  it("refuses a document with an open BLOCKING ticket and lists the ticket", async () => {
    const ticket = await evidenceMock.reportProblem(ITEM, "구버전 문서", "val-1", REF.document_id); // OTHER, BLOCKING, OPEN
    let caught: unknown = null;
    try {
      await evidenceMock.approveRelease(SESSION, REF);
    } catch (e) {
      caught = e;
    }
    expect(caught).toBeInstanceOf(ApiError);
    expect((caught as ApiError).status).toBe(409);
    expect(openBlockingTicketIds(caught)).toEqual([ticket.id]);
  });
});
