"""문서별 소제목 선택 + 근거 요약 (Document Focus). 담당: 최윤지. SIMULATION / NOT FOR REGULATORY USE.

**PROPOSED — 백업 브랜치 ``backup/gpt-document-focus`` 전용 (main 미병합).** 기본 비활성.

EVIDENCE_ANSWER 경로에서 B0 Top 5 문서 **각각에 대해 독립적으로**:
1. 그 문서(정확히 같은 DocRef: id·version·sha256)의 저장 청크로 전체 소제목 구조와 원문을 복원합니다 (``build_sections``).
2. ``request_text`` + 그 문서의 소제목 목록 + 그 문서 본문만 모델에 한 번 보냅니다 (문서당 1회, 다른 문서 정보 없음).
3. 모델은 답이 가장 직접적으로 들어 있는 소제목 하나(또는 NOT_FOUND)와, 그 소제목 원문에서 그대로 복사한 인용, 짧은 요약을 냅니다.
4. 서버가 결정적으로 검증합니다 (``validate_focus``). 하나라도 실패하면 요약을 보여 주지 않습니다 (``UNVERIFIED``).

Top 5의 순위·문서는 바꾸지 않습니다. 결과는 참고용이며 증빙 선택·Rule Engine·미리 검사·QA·Release Gate 입력이 아닙니다.

상태 (기존 답변 상태 코드를 재사용하고 검증 실패만 추가):
- ``ANSWERED``     검증된 소제목·요약·인용 (화면에 표시)
- ``NO_EVIDENCE``  이 문서에 답이 없다고 판단 (소제목·요약을 억지로 만들지 않음)
- ``UNVERIFIED``   모델 출력이 검증을 통과하지 못함 (요약 미표시, 사유 코드만)
- ``UNAVAILABLE``  백엔드 미설정·외부 전송 차단·모델 오류·문서 버전 불일치·ACL 밖 (요약 미표시)
- ``NOT_REQUESTED`` DOCUMENT_SEARCH 경로 (API 계층에서 사용)

**외부 전송 (contracts §0-3):** 현재 계약은 문서 본문·청크·제목·인용 구절(실제·합성 모두)의 외부 모델 전송을 금지합니다.
따라서 ``runs_locally is True``가 아닌 백엔드(예: OpenAI)는 별도 승인 스위치(``EXTERNAL_DOC_TRANSFER_ENV``가 정확히
``approved``)가 없으면 **네트워크 호출 전에** ``UNAVAILABLE``(``EXTERNAL_DOC_TRANSFER_BLOCKED``)로 막힙니다. 이 스위치는
§0-3 개정(팀 합의) 전에는 켜지 않습니다. Jev용 ``EXTERNAL_LLM_TRANSFER``(질문 전용)와는 별개입니다.
로그에는 질문·본문·인용·요약을 남기지 않습니다 (사유 코드·지연·토큰만).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import json
import logging
import os
import re
import time

from rag_service.answer import (ANSWERED, JUDGMENT, MIN_OVERLAP, NO_EVIDENCE, NOT_REQUESTED, NUMBER_OR_CODE, UNAVAILABLE,
                                Completion, content_overlap)
from rag_service.evidence import normalize

logger = logging.getLogger(__name__)

UNVERIFIED = "UNVERIFIED"
STATUSES = (ANSWERED, NO_EVIDENCE, UNVERIFIED, UNAVAILABLE, NOT_REQUESTED)
PROMPT_VERSION = "document-focus-v1"
FOUND, NOT_FOUND = "FOUND", "NOT_FOUND"
NONE_ID = "NONE"
MAX_SUMMARY = 240  # 글자. 짧은 요약 (화면 카드 한 줄~두 줄)
MIN_QUOTE, MAX_QUOTE = 4, 400
HEADER_LABEL = "(문서 머리말)"  # section_path 없는 첫 청크(제목·기본 정보 표)

BACKEND_ENV = "EVIDENCE_FOCUS_BACKEND"  # "" (끔, 기본) | "ollama" | "openai"
EXTERNAL_DOC_TRANSFER_ENV = "EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER"  # "approved"일 때만 외부 백엔드 호출 (기본 차단)
MAX_PARALLEL_ENV = "EVIDENCE_FOCUS_MAX_PARALLEL"

SYSTEM_PROMPT = """당신은 제약회사 내부 직원용 감사 대응 시스템(합성 데이터 시뮬레이션)의 문서 근거 요약 도우미입니다.
사용자 메시지에는 질문과 **문서 1건**의 소제목 목록·본문만 있습니다. 이 문서만 보고 답합니다.
규칙:
1. 질문의 답이 가장 직접적으로 적힌 소제목을 **하나만** 고릅니다(section_id). 여러 곳에 걸쳐 있으면 답의 핵심 값이 있는 곳 하나를 고릅니다.
2. 이 문서에 질문의 답이 없으면 status를 NOT_FOUND, section_id를 NONE, summary·evidence_quote를 빈 문자열로 둡니다. 억지로 고르지 않습니다.
3. evidence_quote는 고른 소제목의 본문에서 **한 글자도 바꾸지 않고** 복사한 연속 구절입니다(답을 뒷받침하는 부분, 200자 이내).
4. summary는 고른 소제목 본문만 근거로 한두 문장(200자 이내)으로 씁니다. 숫자·날짜·Lot·문서번호·코드는 본문에 적힌 그대로 씁니다.
5. 다른 문서나 일반 지식을 쓰지 않습니다. 본문에 없는 사실을 만들지 않습니다.
6. 문서의 적격성, 승인 여부, 제출·공개·사용 가능 여부, 규제 적합성을 판단하거나 권고하지 않습니다."""


@dataclass(frozen=True)
class Section:
    section_id: str  # "S1".. (요청 안에서만 유효)
    section_path: str | None
    page_start: int
    page_end: int
    text: str

    @property
    def label(self) -> str:
        return self.section_path or HEADER_LABEL


@dataclass(frozen=True)
class DocumentFocus:
    document: object  # DocRef of the Top 5 hit (unchanged)
    status: str
    reason: str | None = None
    section_path: str | None = None
    page: int | None = None
    summary: str | None = None
    evidence_quote: str | None = None
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: float | None = None
    meta: dict = field(default_factory=dict)


def build_sections(chunks, ref) -> list[Section]:
    """그 DocRef(id·version·sha256 모두 같음)의 청크를 chunk_index 순서로 이어 소제목 단위로 복원합니다."""
    mine = sorted((c for c in chunks if c.document.ref == ref), key=lambda c: c.chunk_index)
    out: list[Section] = []
    for c in mine:
        if out and out[-1].section_path == c.section_path:
            last = out[-1]
            out[-1] = Section(last.section_id, last.section_path, last.page_start, max(last.page_end, c.page_end),
                              last.text + "\n" + c.text)
        else:
            out.append(Section(f"S{len(out) + 1}", c.section_path, c.page_start, c.page_end, c.text))
    return out


def focus_schema(section_ids) -> dict:
    """OpenAI ``response_format`` 형식 (Ollama 백엔드는 ``json_schema.schema``를 ``format``으로 씀). 모든 칸 필수."""
    return {"type": "json_schema", "json_schema": {"name": "document_focus", "strict": True, "schema": {
        "type": "object", "additionalProperties": False,
        "required": ["status", "section_id", "evidence_quote", "summary"],
        "properties": {
            "status": {"type": "string", "enum": [FOUND, NOT_FOUND]},
            "section_id": {"type": "string", "enum": [*section_ids, NONE_ID]},
            "evidence_quote": {"type": "string"},
            "summary": {"type": "string"}}}}}


def user_message(request_text: str, title: str, sections: list[Section]) -> str:
    lines = [f"질문: {request_text}", f"문서: {title}", "", "[소제목 목록]"]
    lines += [f"{s.section_id} | {s.label} | 페이지 {s.page_start}" + (f"-{s.page_end}" if s.page_end != s.page_start else "")
              for s in sections]
    lines += ["", "[본문]"]
    for s in sections:
        lines += [f"[{s.section_id}] {s.label}", s.text, ""]
    return "\n".join(lines)


def _page_of(quote: str, section: Section, pages) -> int | None:
    """인용이 소제목 원문과 그 소제목 페이지 범위 안의 파서 페이지 원문 모두에 있으면 그 페이지 (``Evidence.page_of``와 같은 규칙)."""
    q = normalize(quote)
    if not q or q not in normalize(section.text):
        return None
    for p in pages:
        if section.page_start <= p.page <= section.page_end and q in normalize(p.text):
            return p.page
    return None


def validate_focus(raw, sections: list[Section], pages) -> tuple[str, str | None, Section | None, int | None, str | None, str | None]:
    """모델 JSON → (status, reason, section, page, summary, quote). 결정적 검사, all-or-nothing."""
    if not isinstance(raw, dict) or raw.get("status") not in (FOUND, NOT_FOUND):
        return UNVERIFIED, "INVALID_OUTPUT", None, None, None, None
    if raw["status"] == NOT_FOUND:
        return NO_EVIDENCE, "MODEL_NOT_FOUND", None, None, None, None
    by_id = {s.section_id: s for s in sections}
    section = by_id.get(raw.get("section_id"))
    if section is None:
        return UNVERIFIED, "UNKNOWN_SECTION", None, None, None, None
    quote, summary = (raw.get("evidence_quote") or "").strip(), (raw.get("summary") or "").strip()
    if not summary or len(summary) > MAX_SUMMARY:
        return UNVERIFIED, "INVALID_SUMMARY", section, None, None, None
    if len(re.sub(r"\s+", "", quote)) < MIN_QUOTE or len(quote) > MAX_QUOTE:
        return UNVERIFIED, "INVALID_QUOTE", section, None, None, None
    page = _page_of(quote, section, pages)
    if page is None:
        return UNVERIFIED, "QUOTE_NOT_IN_SECTION", section, None, None, None
    body = normalize(section.text)
    if [t for t in NUMBER_OR_CODE.findall(summary) if t not in body]:
        return UNVERIFIED, "UNSUPPORTED_FACT", section, page, None, None  # 숫자·날짜·Lot·코드가 이 소제목 원문에 없음
    if JUDGMENT.search(summary):
        return UNVERIFIED, "JUDGMENT_EXPRESSION", section, page, None, None
    if content_overlap(summary, body) < MIN_OVERLAP:
        return UNVERIFIED, "LOW_OVERLAP", section, page, None, None
    return ANSWERED, None, section, page, summary, normalize(quote)


def external_transfer_approved(environ=None) -> bool:
    env = os.environ if environ is None else environ
    return (env.get(EXTERNAL_DOC_TRANSFER_ENV) or "").strip() == "approved"


class DocumentFocusService:
    """Top 5 문서마다 독립 호출. ``backend``는 ``complete(system, user, schema) -> Completion``과 ``runs_locally``, ``model``."""

    prompt_version = PROMPT_VERSION

    def __init__(self, backend, *, external_transfer_approved: bool = False, max_parallel: int = 1, backend_name: str = ""):
        self.backend, self.max_parallel = backend, max(1, int(max_parallel))
        self.external_ok, self.backend_name = external_transfer_approved, backend_name

    @property
    def model(self) -> str | None:
        return getattr(self.backend, "model", None)

    def transfer_allowed(self) -> bool:
        return getattr(self.backend, "runs_locally", None) is True or self.external_ok

    def run(self, chunks, page_source, request_text: str, hits, allowed_document_ids) -> tuple[DocumentFocus, ...]:
        allowed = set(allowed_document_ids or ())
        jobs = [(h, chunks, page_source, request_text, allowed) for h in hits]
        if self.max_parallel > 1 and len(jobs) > 1:
            with ThreadPoolExecutor(max_workers=min(self.max_parallel, len(jobs))) as pool:
                return tuple(pool.map(lambda j: self._one(*j), jobs))
        return tuple(self._one(*j) for j in jobs)

    def _one(self, hit, chunks, page_source, request_text, allowed) -> DocumentFocus:
        ref = hit.document
        if ref.document_id not in allowed:
            return DocumentFocus(ref, UNAVAILABLE, "OUTSIDE_ACL")
        sections = build_sections(chunks, ref)
        if not sections:
            return DocumentFocus(ref, UNAVAILABLE, "DOCUMENT_VERSION_MISMATCH")  # 저장 청크가 이 version·sha256이 아님
        if not self.transfer_allowed():
            return DocumentFocus(ref, UNAVAILABLE, "EXTERNAL_DOC_TRANSFER_BLOCKED")  # 네트워크 호출 전 차단
        try:
            pages = page_source(ref)
        except Exception:  # noqa: BLE001 — page source failure: no summary, keep Top 5
            logger.warning("document focus: page source failed")
            return DocumentFocus(ref, UNAVAILABLE, "PAGE_SOURCE_ERROR")
        t0 = time.perf_counter()
        try:
            out: Completion = self.backend.complete(SYSTEM_PROMPT, user_message(request_text, hit.title, sections),
                                                    focus_schema([s.section_id for s in sections]))
        except Exception as exc:  # noqa: BLE001 — any backend failure: no summary, keep Top 5
            logger.warning("document focus model error: %s", type(exc).__name__)
            return DocumentFocus(ref, UNAVAILABLE, "MODEL_ERROR", model=self.model,
                                 latency_ms=round((time.perf_counter() - t0) * 1000, 1))
        common = {"model": out.model or self.model, "input_tokens": out.input_tokens, "output_tokens": out.output_tokens,
                  "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}
        if out.refusal:
            return DocumentFocus(ref, UNVERIFIED, "MODEL_REFUSAL", **common)
        if out.finish_reason != "stop":
            return DocumentFocus(ref, UNVERIFIED, "INCOMPLETE_OUTPUT", **common)
        try:
            raw = json.loads(out.content or "")
        except ValueError:
            return DocumentFocus(ref, UNVERIFIED, "INVALID_OUTPUT", **common)
        status, reason, section, page, summary, quote = validate_focus(raw, sections, pages)
        logger.info("document focus status=%s reason=%s model=%s latency_ms=%s", status, reason, common["model"], common["latency_ms"])
        shown = status == ANSWERED
        return DocumentFocus(ref, status, reason, section.section_path if (shown and section) else None,
                             page if shown else None, summary if shown else None, quote if shown else None, **common,
                             meta={"section_id": raw.get("section_id") if isinstance(raw, dict) else None,
                                   "section_label": section.label if section else None,
                                   # 내부 진단 전용(평가 분석): API 응답·기록 payload·로그로 나가지 않음
                                   "raw_summary": raw.get("summary") if isinstance(raw, dict) else None,
                                   "raw_quote": raw.get("evidence_quote") if isinstance(raw, dict) else None})


def focus_service_from_env(environ=None) -> DocumentFocusService | None:
    """운영 구성. ``EVIDENCE_FOCUS_BACKEND``가 비어 있으면 None(기능 꺼짐). 잘못된 설정도 None (fail-closed)."""
    env = os.environ if environ is None else environ
    name = (env.get(BACKEND_ENV) or "").strip().lower()
    if not name:
        return None
    try:
        parallel_default = 5 if name == "openai" else 1
        parallel = int((env.get(MAX_PARALLEL_ENV) or "").strip() or parallel_default)
        if name == "ollama":
            from rag_service.answer import LOCAL_TIMEOUT_ENV, LOCAL_URL_ENV
            from rag_service.local_backend import DEFAULT_TIMEOUT_S, OllamaBackend
            url = (env.get(LOCAL_URL_ENV) or "").strip()
            if not url:
                return None
            timeout = float((env.get(LOCAL_TIMEOUT_ENV) or "").strip() or DEFAULT_TIMEOUT_S)
            return DocumentFocusService(OllamaBackend(url, timeout_s=timeout), max_parallel=parallel, backend_name="ollama")
        if name == "openai":
            from rag_service.openai_backend import OpenAIDocumentBackend, openai_backend_from_env
            backend: OpenAIDocumentBackend | None = openai_backend_from_env(env)
            if backend is None:
                return None
            return DocumentFocusService(backend, external_transfer_approved=external_transfer_approved(env),
                                        max_parallel=parallel, backend_name="openai")
    except Exception as exc:  # noqa: BLE001 — bad settings: feature off, never crash the search
        logger.warning("document focus not configured: %s", type(exc).__name__)
        return None
    logger.warning("document focus: unknown backend %r", name)
    return None


__all__ = ["DocumentFocus", "DocumentFocusService", "Section", "UNVERIFIED", "STATUSES", "PROMPT_VERSION", "build_sections",
           "focus_schema", "user_message", "validate_focus", "focus_service_from_env", "external_transfer_approved"]
