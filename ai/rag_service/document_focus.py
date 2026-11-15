"""문서별 근거 탐색 + 소제목 출처 + 근거 요약 (Document Focus v2). 담당: 최윤지. SIMULATION / NOT FOR REGULATORY USE.

**PROPOSED — 백업 브랜치 ``backup/gpt-document-focus`` 전용 (main 미병합).** 기본 비활성.

EVIDENCE_ANSWER 경로에서 B0 Top 5 문서 **각각에 대해 독립적으로** (문서당 모델 1회):
1. 그 문서(정확히 같은 DocRef: id·version·sha256)의 저장 청크로 **본문 전체**를 복원하고 줄마다 번호를 붙입니다
   (``build_sections`` → ``build_lines``). 소제목 목록은 따로 주지 않습니다(제목 줄은 본문 속 한 줄일 뿐).
2. 모델은 본문 전체에서 ``request_text``에 직접 답하는 **근거 줄 번호**를 먼저 내고(``evidence_lines``), 그 근거 줄
   내용만으로 요약을 씁니다. 모델은 소제목·인용문을 만들지 않습니다.
3. 서버가 줄 번호를 실제 문서 줄로 풀고 → 근거가 실제로 속한 소제목을 **문서 구조에서 역매핑**(``section_path``)하고 →
   페이지를 파서 원문에서 찾고 → 요약을 그 근거 줄에만 대조해 결정적으로 검증합니다(``validate_focus``).
   하나라도 실패하면 소제목·요약을 보여 주지 않습니다(``UNVERIFIED``, fail-closed).

사용자 출력은 문서당 **소제목 출처 1개 + 요약 1개**뿐입니다. 근거 줄 텍스트·줄 번호·페이지는 내부 검증·PDF 이동에만 씁니다.
v1(``document-focus-v1``, 소제목을 먼저 고르고 그 소제목 전체를 요약)은 커밋 ``32d3395``에 남아 있습니다.

Top 5의 순위·문서는 바꾸지 않습니다. 결과는 참고용이며 증빙 선택·Rule Engine·미리 검사·QA·Release Gate 입력이 아닙니다.

상태: ``ANSWERED`` · ``NO_EVIDENCE``(근거 없음) · ``UNVERIFIED``(검증 실패) · ``UNAVAILABLE``(미설정·차단·오류·버전 불일치·ACL 밖)

**외부 전송 (contracts §0-3):** 문서 본문·제목(실제·합성 모두)의 외부 모델 전송은 금지입니다. ``runs_locally is True``가 아닌
백엔드는 ``EXTERNAL_DOC_TRANSFER_ENV``가 정확히 ``approved``가 아니면 **네트워크 호출 전에** ``UNAVAILABLE``
(``EXTERNAL_DOC_TRANSFER_BLOCKED``)로 막힙니다. 로그에는 질문·본문·요약을 남기지 않습니다 (사유 코드·지연·토큰만).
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
PROMPT_VERSION = "document-focus-v2.1.1"
FOUND, NOT_FOUND = "FOUND", "NOT_FOUND"
FULL, PARTIAL = "FULL", "PARTIAL"  # 고른 소제목의 근거만으로 질문에 다 답하는가 / 일부만 답하는가
MAX_SUMMARY = 240  # 글자. 짧은 요약 (화면 카드 한 줄~두 줄)
MAX_EVIDENCE_LINES = 6  # 근거 줄 상한 — 답에 꼭 필요한 줄만
HEADER_LABEL = "(문서 머리말)"  # section_path 없는 첫 청크(제목·기본 정보 표)

BACKEND_ENV = "EVIDENCE_FOCUS_BACKEND"  # "" (끔, 기본) | "ollama" | "openai"
EXTERNAL_DOC_TRANSFER_ENV = "EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER"  # "approved"일 때만 외부 백엔드 호출 (기본 차단)
MAX_PARALLEL_ENV = "EVIDENCE_FOCUS_MAX_PARALLEL"

SYSTEM_PROMPT = """당신은 제약회사 내부 직원용 감사 대응 시스템(합성 데이터 시뮬레이션)의 문서 근거 탐색·요약 도우미입니다.
사용자 메시지에는 질문과 **문서 1건의 본문 전체**가 줄 번호(L1, L2, …)와 함께 있습니다. 이 문서만 보고 답합니다.
본문은 "=== 소제목: … ===" 표시 줄로 소제목 경계가 나뉩니다. 표시 줄에는 번호가 없고 근거로 고를 수 없습니다. 경계 표시는 근거 줄이 어느 소제목 안에 있는지 알려 줄 뿐이며, 제목으로 고르라는 뜻이 아닙니다.
순서:
1. 본문 전체의 문장·표·수치·조건을 읽고, 질문에 가장 직접적으로 답하는 줄을 찾습니다. 소제목 제목이 질문과 비슷한지가 아니라 그 줄의 내용이 질문에 답하는지로 고릅니다. 일반 원칙·절차 설명보다 이 문서에 적힌 구체적인 값·기준·날짜·조건이 있는 줄을 우선합니다.
2. evidence_lines(숫자만, 1~6개)는 이 순서로 고릅니다. (a) 먼저 질문에 가장 직접적으로 답하는 줄 하나를 기준 줄로 정하고 맨 앞에 적습니다. (b) 나머지 줄은 **기준 줄과 같은 "=== 소제목: … ===" 표시 아래에서만** 고릅니다. (c) 다른 표시 아래에 있는 줄은 질문에 필요해 보여도 고르지 않습니다 — 서로 다른 표시 아래의 줄이 섞이면 답 전체가 버려집니다. 소제목 제목 줄만 고르지 않습니다.
3. answer_scope: 고른 근거 줄만으로 질문에 다 답할 수 있으면 FULL, 답이 다른 소제목에도 흩어져 있어 일부만 답하면 PARTIAL입니다.
4. summary는 고른 근거 줄에 적힌 내용만으로 질문에 답하는 한두 문장(200자 이내)입니다. 다른 소제목에 있는 내용은 질문에 필요하더라도 쓰지 않습니다. 숫자·날짜·Lot·문서번호·코드·판정값은 근거 줄에 적힌 그대로 쓰고, 근거 줄에 없는 값은 질문에 있더라도 쓰지 않습니다. 줄 번호·소제목 이름·"문서에 따르면" 같은 출처 설명은 쓰지 않습니다.
5. 이 문서에 질문의 답이 없거나, 문서가 질문이 묻는 대상(제품·Lot·변경번호·문서 버전 등)과 다르면 status를 NOT_FOUND, evidence_lines를 빈 배열, answer_scope를 PARTIAL, summary를 빈 문자열로 둡니다. 억지로 고르지 않습니다.
6. 다른 문서나 일반 지식을 쓰지 않습니다. 본문에 없는 사실을 만들지 않습니다.
7. 문서의 적격성, 승인 여부, 제출·공개·사용 가능 여부, 규제 적합성을 판단하거나 권고하지 않습니다."""

# 요약 겹침(LOW_OVERLAP)을 잴 때만 빼는 서술·출처 표현. 사실 검사(숫자·코드)와는 무관 — 사실 기준을 완화하지 않음
_REPORTING = re.compile(r"(기재|기록|명시|표시|작성|정리|제시|설정|규정)(되어|돼)\s*있(습니다|다|음)|적혀\s*있(습니다|다|음)"
                        r"|나와\s*있(습니다|다|음)|(으)?로\s*되어\s*있(습니다|다|음)|확인(됩니다|된다|됨)|따르면|해당\s*문서|본문|이\s*문서")


@dataclass(frozen=True)
class Section:
    section_id: str  # "S1".. (내부 전용)
    section_path: str | None
    page_start: int
    page_end: int
    text: str

    @property
    def label(self) -> str:
        return self.section_path or HEADER_LABEL


@dataclass(frozen=True)
class Line:
    """본문 한 줄. ``line_no``는 요청 안에서만 유효(1..N, 문서 순서). 소제목은 문서 구조에서 정해짐."""
    line_no: int
    section: Section
    text: str  # 공백을 접은 줄 원문
    heading: bool  # 소제목 제목 줄 (단독 근거로는 인정하지 않음)


@dataclass(frozen=True)
class DocumentFocus:
    document: object  # DocRef of the Top 5 hit (unchanged)
    status: str
    reason: str | None = None
    section_path: str | None = None  # 근거가 실제로 속한 소제목 (ANSWERED일 때만)
    page: int | None = None  # 근거 첫 줄이 있는 페이지 (내부·PDF 이동용)
    summary: str | None = None
    evidence_text: str | None = None  # 시스템이 문서에서 뽑은 근거 줄 원문 (내부 전용 — API로 내보내지 않음)
    answer_scope: str | None = None  # FULL | PARTIAL — 고른 소제목 근거만으로 다 답하는가 (ANSWERED일 때만)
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


def build_lines(sections: list[Section]) -> list[Line]:
    """본문 전체를 문서 순서대로 줄 단위로 나눠 번호를 붙입니다. 빈 줄은 뺍니다. 줄은 자기 소제목을 압니다."""
    out: list[Line] = []
    for s in sections:
        titles = {normalize(p) for p in (s.section_path or "").split(" > ") if p.strip()}
        for raw in s.text.splitlines():
            t = normalize(raw)
            if t:
                out.append(Line(len(out) + 1, s, t, t in titles))
    return out


def focus_schema() -> dict:
    """OpenAI ``response_format`` 형식 (Ollama 백엔드는 ``json_schema.schema``를 ``format``으로 씀). 모든 칸 필수.
    칸 순서가 곧 생성 순서: 근거 줄 → 답의 범위 → 요약. 소제목 칸은 없음(서버가 근거 위치로 정함)."""
    return {"type": "json_schema", "json_schema": {"name": "document_focus", "strict": True, "schema": {
        "type": "object", "additionalProperties": False,
        "required": ["status", "evidence_lines", "answer_scope", "summary"],
        "properties": {
            "status": {"type": "string", "enum": [FOUND, NOT_FOUND]},
            "evidence_lines": {"type": "array", "items": {"type": "integer"}},
            "answer_scope": {"type": "string", "enum": [FULL, PARTIAL]},
            "summary": {"type": "string"}}}}}


def boundary_marker(section: Section) -> str:
    """소제목 경계 표시 줄 (번호 없음 — 근거로 고를 수 없음). 파서가 준 section_path 그대로, 없으면 머리말."""
    return f"=== 소제목: {section.label} ==="


def sections_are_unambiguous(sections: list[Section]) -> bool:
    """같은 소제목 경로가 떨어진 두 곳에 나오면 경계가 불명확 → 소제목 출처를 정하지 않음 (fail-closed)."""
    paths = [s.section_path for s in sections]
    return len(paths) == len(set(paths))


def user_message(request_text: str, title: str, lines: list[Line]) -> str:
    out = [f"질문: {request_text}", f"문서: {title}", "",
           "[본문 — 각 줄 앞의 L번호가 줄 번호입니다. \"=== 소제목: … ===\" 줄은 소제목 경계 표시입니다(번호 없음)]"]
    current = None
    for ln in lines:
        if ln.section is not current:
            current = ln.section
            out.append(boundary_marker(current))
        out.append(f"L{ln.line_no} | {ln.text}")
    out += ["", REMINDER]
    return "\n".join(out)


# v2.1.1: 사전 테스트(G049)에서 모델이 한 소제목 규칙보다 '다 답하기'를 앞세워 여러 소제목 줄을 섞음 → 끝에 다시 알림
REMINDER = ("[확인] evidence_lines의 첫 번째 값은 질문에 가장 직접적으로 답하는 기준 줄입니다. 나머지 줄은 모두 기준 줄과 "
            "같은 \"=== 소제목: … ===\" 표시 아래의 줄이어야 합니다. 다른 표시 아래의 줄을 섞으면 답 전체가 버려집니다. "
            "그래서 질문의 일부만 답하게 되면 answer_scope를 PARTIAL로 합니다.")
# v2.1.2(기준 줄 = 값이 가장 많은 줄, 요약은 고른 줄 값만)는 G049 사전 테스트에서 SPANS 4건으로 나빠져 되돌림 (결과는 보존)


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _page_of(evidence: list[Line], section: Section, pages) -> int | None:
    """근거 줄(제목 줄 제외)이 그 소제목 페이지 범위 안의 파서 페이지 원문에 있으면 그 페이지. 공백 차이는 무시
    (PDF 줄바꿈이 단어 중간을 끊는 경우 — 글자·순서는 그대로 비교)."""
    body = [ln for ln in evidence if not ln.heading] or evidence
    for ln in body:
        q = _squash(ln.text)
        for p in pages:
            if section.page_start <= p.page <= section.page_end and q and q in _squash(p.text):
                return p.page
    return None


def _token_supported(token: str, evidence: list[Line]) -> bool:
    """요약의 숫자·코드가 근거 줄에 그대로 있는가. 줄 안의 공백은 그대로, **줄 경계만** 이어 붙여 봄
    (줄바꿈으로 끊긴 '2025-07-\\n18' 허용). 줄 안의 다른 공백을 지워 새 값이 생기는 일은 없음."""
    spaced = " ".join(ln.text for ln in evidence)
    joined = "".join(ln.text for ln in evidence)
    return token in spaced or token in joined


def validate_focus(raw, lines: list[Line], pages):
    """모델 JSON → (status, reason, section, page, summary, evidence_lines). 결정적 검사, all-or-nothing."""
    if not isinstance(raw, dict) or raw.get("status") not in (FOUND, NOT_FOUND):
        return UNVERIFIED, "INVALID_OUTPUT", None, None, None, []
    if raw["status"] == NOT_FOUND:
        return NO_EVIDENCE, "MODEL_NOT_FOUND", None, None, None, []
    if raw.get("answer_scope") not in (FULL, PARTIAL):
        return UNVERIFIED, "INVALID_OUTPUT", None, None, None, []
    ids = raw.get("evidence_lines")
    by_no = {ln.line_no: ln for ln in lines}
    if (not isinstance(ids, list) or not ids or len(ids) > MAX_EVIDENCE_LINES or len(set(ids)) != len(ids)
            or any(not isinstance(i, int) or isinstance(i, bool) or i not in by_no for i in ids)):
        return UNVERIFIED, "INVALID_EVIDENCE", None, None, None, []
    evidence = [by_no[i] for i in sorted(ids)]
    if all(ln.heading for ln in evidence):
        return UNVERIFIED, "HEADING_ONLY", None, None, None, evidence  # 제목만 보고 고른 경우
    sections = {id(ln.section): ln.section for ln in evidence}
    if len(sections) != 1:
        return UNVERIFIED, "EVIDENCE_SPANS_SECTIONS", None, None, None, evidence  # 출처는 소제목 하나여야 함
    section = next(iter(sections.values()))
    page = _page_of(evidence, section, pages)
    if page is None:
        return UNVERIFIED, "EVIDENCE_NOT_ON_PAGE", section, None, None, evidence  # 저장 청크와 PDF 원문 불일치
    summary = (raw.get("summary") or "").strip()
    if not summary or len(summary) > MAX_SUMMARY:
        return UNVERIFIED, "INVALID_SUMMARY", section, page, None, evidence
    if [t for t in NUMBER_OR_CODE.findall(summary) if not _token_supported(t, evidence)]:
        return UNVERIFIED, "UNSUPPORTED_FACT", section, page, None, evidence  # 근거 줄에 없는 숫자·날짜·Lot·코드
    if JUDGMENT.search(summary):
        return UNVERIFIED, "JUDGMENT_EXPRESSION", section, page, None, evidence
    if content_overlap(_REPORTING.sub("", summary), " ".join(ln.text for ln in evidence)) < MIN_OVERLAP:
        return UNVERIFIED, "LOW_OVERLAP", section, page, None, evidence  # 근거 줄과 내용이 동떨어진 요약
    return ANSWERED, None, section, page, summary, evidence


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
        lines = build_lines(sections)
        if not lines:
            return DocumentFocus(ref, UNAVAILABLE, "DOCUMENT_VERSION_MISMATCH")  # 저장 청크가 이 version·sha256이 아님
        if not sections_are_unambiguous(sections):
            return DocumentFocus(ref, UNAVAILABLE, "AMBIGUOUS_SECTIONS")  # 경계 불명확: 소제목을 지어내지 않음 (호출 전)
        if not self.transfer_allowed():
            return DocumentFocus(ref, UNAVAILABLE, "EXTERNAL_DOC_TRANSFER_BLOCKED")  # 네트워크 호출 전 차단
        try:
            pages = page_source(ref)
        except Exception:  # noqa: BLE001 — page source failure: no summary, keep Top 5
            logger.warning("document focus: page source failed")
            return DocumentFocus(ref, UNAVAILABLE, "PAGE_SOURCE_ERROR")
        t0 = time.perf_counter()
        try:
            out: Completion = self.backend.complete(SYSTEM_PROMPT, user_message(request_text, hit.title, lines), focus_schema())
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
        status, reason, section, page, summary, evidence = validate_focus(raw, lines, pages)
        logger.info("document focus status=%s reason=%s model=%s latency_ms=%s", status, reason, common["model"], common["latency_ms"])
        shown = status == ANSWERED
        return DocumentFocus(
            ref, status, reason, section.section_path if shown else None, page if shown else None,
            summary if shown else None, "\n".join(ln.text for ln in evidence) if shown else None,
            raw.get("answer_scope") if shown else None, **common,
            # 내부 진단 전용(평가 분석): API 응답·기록 payload·로그로 나가지 않음
            meta={"evidence_lines": [ln.line_no for ln in evidence],
                  "evidence_text": "\n".join(ln.text for ln in evidence) or None,
                  "section_label": section.label if section else None,
                  "raw_summary": raw.get("summary") if isinstance(raw, dict) else None,
                  "raw_evidence_lines": raw.get("evidence_lines") if isinstance(raw, dict) else None,
                  "n_lines": len(lines), "answer_scope": raw.get("answer_scope") if isinstance(raw, dict) else None})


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


__all__ = ["DocumentFocus", "DocumentFocusService", "Line", "Section", "UNVERIFIED", "STATUSES", "PROMPT_VERSION",
           "build_lines", "build_sections", "focus_schema", "user_message", "validate_focus", "focus_service_from_env",
           "external_transfer_approved"]
