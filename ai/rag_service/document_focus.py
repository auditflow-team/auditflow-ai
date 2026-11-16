"""문서별 근거 탐색 + 근거 기반 요약 + 소제목 출처 목록 (Document Focus v3). 담당: 최윤지. SIMULATION / NOT FOR REGULATORY USE.

**PROPOSED — 백업 브랜치 ``backup/gpt-document-focus-v3`` 전용 (main 미병합).** 기본 비활성.
기준선 v2.1.1(소제목 1개)은 브랜치 ``backup/gpt-document-focus``(커밋 ``650559b``)에 그대로 있습니다.

EVIDENCE_ANSWER 경로에서 B0 Top 5 문서 **각각에 대해 독립적으로** (문서당 모델 1회):
1. 그 문서(정확히 같은 DocRef)의 저장 청크로 **본문 전체**를 복원하고 줄마다 번호(L1…)를, 소제목 사이에 번호 없는 경계 표시를 붙입니다.
2. 모델은 ``request_text``를 확인할 사실 단위(요구사항)로 나누고, 요구사항마다 근거 줄 번호를 찾고(소제목 개수 제한 없음),
   요약 문장마다 어떤 요구사항·근거 줄에서 나왔는지 연결합니다. 모델은 소제목·페이지·근거 원문을 쓰지 않습니다.
3. 서버가 줄 번호를 실제 문서 줄로 풀어 **소제목·페이지·근거 원문을 문서 구조에서 결정**하고, 요약 **문장마다** 그 문장에 연결된
   근거 줄(+표 머리글)만으로 검증합니다(``rag_service.focus_checks``). 답의 범위(FULL/PARTIAL)도 서버가 요구사항 충족으로 다시 정합니다.
   한 문장이라도 검증하지 못하면 문서 전체 요약을 보여 주지 않습니다(``UNVERIFIED``, 보류).

사용자 출력: 문서당 **요약 1개 + 그 요약을 뒷받침하는 실제 소제목 출처 목록(복수, 페이지)**. 근거 없으면 확인 불가 상태만.
FULL/PARTIAL/NOT_FOUND/REVIEW_REQUIRED는 내부 상태이며 화면에는 "일부 답변" 여부만 나갑니다.

**외부 전송 (contracts §0-3):** 문서 본문·제목의 외부 모델 전송은 금지입니다. ``runs_locally is True``가 아닌 백엔드는
``EXTERNAL_DOC_TRANSFER_ENV``가 정확히 ``approved``가 아니면 **네트워크 호출 전에** ``UNAVAILABLE``(``EXTERNAL_DOC_TRANSFER_BLOCKED``).
로그에는 질문·본문·요약을 남기지 않습니다 (사유 코드·지연·토큰만).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import json
import logging
import os
import re
import time

from rag_service.answer import ANSWERED, JUDGMENT, NO_EVIDENCE, NOT_REQUESTED, UNAVAILABLE, Completion
from rag_service.evidence import normalize
from rag_service.focus_checks import check_sentence

logger = logging.getLogger(__name__)

UNVERIFIED = "UNVERIFIED"
STATUSES = (ANSWERED, NO_EVIDENCE, UNVERIFIED, UNAVAILABLE, NOT_REQUESTED)
PROMPT_VERSION = "document-focus-v3"
VALIDATOR_VERSION = "focus-validator-v3.1"  # 프롬프트는 v3 그대로, 검증기만 v3.1 (2026-11-15 사전 평가 반영)
FOUND, NOT_FOUND, REVIEW_REQUIRED = "FOUND", "NOT_FOUND", "REVIEW_REQUIRED"
FULL, PARTIAL = "FULL", "PARTIAL"
MAX_REQUIREMENTS = 6
MAX_LINES_PER_REQUIREMENT = 15  # v3.1: 8 → 15 (사전 평가에서 답이 흩어진 요구사항 14줄). 크기 상한일 뿐, 문장은 자기 근거만으로 검사
MAX_EVIDENCE_LINES = 30  # 문서당 근거 줄 전체 상한 (v3.1: 15 → 30)
MAX_SENTENCES = 5
MAX_SENTENCE = 200  # 글자
MAX_SUMMARY = 450  # 문장을 이은 요약 전체
HEADER_LABEL = "(문서 머리말)"

BACKEND_ENV = "EVIDENCE_FOCUS_BACKEND"  # "" (끔, 기본) | "ollama" | "openai"
EXTERNAL_DOC_TRANSFER_ENV = "EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER"  # "approved"일 때만 외부 백엔드 호출 (기본 차단)
MAX_PARALLEL_ENV = "EVIDENCE_FOCUS_MAX_PARALLEL"

SYSTEM_PROMPT = """당신은 제약 GMP 감사 문서의 근거 추출 및 요약 엔진입니다(합성 데이터 시뮬레이션).
임무: 사용자의 감사 요청(질문)에 대해, 제공된 **문서 1건**에서 확인 가능한 사실만 찾아 요약합니다.
당신은 일반적인 질문 답변 모델이 아닙니다. 외부 지식, 추측, 일반적인 GMP 관행, 다른 문서의 내용으로 빈칸을 채우지 않습니다.
본문은 줄 번호(L1, L2, …)가 붙어 있고, "=== 소제목: … ===" 줄은 소제목 경계 표시입니다(번호 없음, 근거로 고를 수 없음).

[근거 탐색]
1. 질문을 확인해야 할 사실 단위(요구사항)로 나눕니다(1~6개). 각 요구사항은 질문에 실제로 있는 것만 씁니다.
2. 문서 전체를 탐색해 요구사항마다 직접 대응하는 근거 줄 번호를 찾습니다. 근거가 여러 소제목에 나뉘어 있으면 모두 모읍니다(소제목 개수 제한 없음).
3. 일반 절차·원칙 설명과 실제 사건·기록 값을 구분합니다. 질문이 실제 기록을 묻으면 절차 설명을 근거로 쓰지 않습니다.
4. 질문에 나온 식별자·수치를 문서의 사실로 간주하지 않습니다. 문서에 없는 정보는 찾았다고 하지 않습니다.
5. 표 값을 근거로 쓸 때는 그 값의 행 줄과, 열 이름이 있는 머리글 줄을 함께 근거 줄로 고릅니다.

[요약 생성]
1. summary_sentences의 각 문장은 그 문장의 evidence_lines에서 직접 확인되는 사실만 씁니다. 문장마다 근거 줄과 요구사항을 연결합니다.
2. 질문과 관련 없는 내용은 뺍니다. 원문의 숫자·단위·날짜·식별자·상태·부정 표현을 그대로 보존합니다.
3. 표의 값은 실제 열 머리글과 행 식별자가 확인될 때만 해석하고, 서로 다른 열의 값을 바꿔 해석하지 않습니다. 열 이름을 추측하지 않습니다.
4. 원문에 없는 인과관계, 승인 여부, 적합 판정, 일정, 담당자를 추론하지 않습니다. 승인 절차 설명을 실제 승인 사실로 쓰지 않습니다.
5. 근거가 부족한 요구사항은 추측하지 않고 status를 NOT_FOUND로 둡니다(요약 문장을 만들지 않음).
6. 간결하게(문장 1~5개, 문장당 200자 이내) 쓰되 질문의 핵심 요구를 빠뜨리지 않습니다. 줄 번호·소제목 이름·"문서에 따르면" 같은 출처 설명은 쓰지 않습니다.

[금지] 근거 없는 숫자·단위·날짜 생성 / 질문에만 있는 식별자를 문서 사실로 사용 / 표 열 이름 추측 / 승인 절차를 실제 승인으로 오인 /
다른 문서 정보 혼합 / 근거 없는 그럴듯한 보완 / 일부만 찾았는데 다 찾았다고 표시 / 근거와 반대 의미로 바꿔 쓰기.

[상태] answer_scope: 모든 요구사항의 근거가 확인되면 FULL, 일부만이면 PARTIAL, 직접 근거가 없으면 NOT_FOUND,
근거가 서로 모순되거나 해석할 수 없으면 REVIEW_REQUIRED. NOT_FOUND·REVIEW_REQUIRED이면 summary_sentences는 빈 배열입니다.
적격성·승인 여부·제출/공개/사용 가능 여부·규제 적합성을 판단하거나 권고하지 않습니다."""

REMINDER = ("[확인] 요구사항마다 근거 줄을 모두 찾되(여러 소제목 가능), 요약 문장마다 그 문장의 evidence_lines에 적힌 값과 사실만 씁니다. "
            "표 값은 머리글 줄도 근거로 고릅니다. 근거가 없는 요구사항은 NOT_FOUND로 두고 답을 만들지 않습니다.")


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
class Source:
    """화면 출처 하나 — 서버가 근거 줄 위치로 정한 실제 소제목·페이지."""
    section_path: str | None  # None = 문서 머리말
    page: int


@dataclass(frozen=True)
class DocumentFocus:
    document: object  # DocRef of the Top 5 hit (unchanged)
    status: str
    reason: str | None = None
    section_path: str | None = None  # 첫 출처 (하위 호환 — v2 응답 칸)
    page: int | None = None  # 첫 출처 페이지
    summary: str | None = None
    evidence_text: str | None = None  # 서버가 문서에서 뽑은 근거 줄 원문 (내부 전용 — API로 내보내지 않음)
    answer_scope: str | None = None  # FULL | PARTIAL (서버가 요구사항 충족으로 다시 정함, ANSWERED일 때만)
    sources: tuple = ()  # tuple[Source, ...] — 요약을 뒷받침하는 출처 (ANSWERED일 때만)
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
    """OpenAI ``response_format`` 형식 (Ollama는 ``json_schema.schema``를 ``format``으로). 모든 칸 필수.
    칸 순서가 곧 생성 순서: 요구사항·근거 줄 → 요약 문장(근거 연결) → 범위. 소제목·페이지·근거 원문 칸은 없음(서버가 정함)."""
    req = {"type": "object", "additionalProperties": False, "required": ["id", "text", "status", "evidence_lines"],
           "properties": {"id": {"type": "string"}, "text": {"type": "string"},
                          "status": {"type": "string", "enum": [FOUND, NOT_FOUND, REVIEW_REQUIRED]},
                          "evidence_lines": {"type": "array", "items": {"type": "integer"}}}}
    sent = {"type": "object", "additionalProperties": False, "required": ["text", "requirement_ids", "evidence_lines"],
            "properties": {"text": {"type": "string"}, "requirement_ids": {"type": "array", "items": {"type": "string"}},
                           "evidence_lines": {"type": "array", "items": {"type": "integer"}}}}
    return {"type": "json_schema", "json_schema": {"name": "document_focus", "strict": True, "schema": {
        "type": "object", "additionalProperties": False,
        "required": ["requirements", "summary_sentences", "answer_scope"],
        "properties": {
            "requirements": {"type": "array", "items": req},
            "summary_sentences": {"type": "array", "items": sent},
            "answer_scope": {"type": "string", "enum": [FULL, PARTIAL, NOT_FOUND, REVIEW_REQUIRED]}}}}}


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


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def line_page(line: Line, pages) -> int | None:
    """그 줄이 소제목 페이지 범위 안의 파서 페이지 원문에 있으면 그 페이지 (공백 차이 무시)."""
    q = _squash(line.text)
    for p in pages:
        if line.section.page_start <= p.page <= line.section.page_end and q and q in _squash(p.text):
            return p.page
    return None


@dataclass(frozen=True)
class Verdict:
    status: str
    reason: str | None = None
    summary: str | None = None
    scope: str | None = None
    sources: tuple = ()
    evidence: tuple = ()  # tuple[Line] — 요약 문장들이 연결한 근거 줄
    detail: dict = field(default_factory=dict)


def _rid(v: str) -> str:
    return v.strip().upper()


def _ids(v) -> bool:
    return isinstance(v, list) and all(isinstance(i, int) and not isinstance(i, bool) for i in v)


def validate_focus(raw, lines: list[Line], pages, request_text: str) -> Verdict:
    """모델 JSON → 검증 결과. 결정적 검사, 문장 하나라도 실패하면 보류(all-or-nothing)."""
    if not isinstance(raw, dict) or raw.get("answer_scope") not in (FULL, PARTIAL, NOT_FOUND, REVIEW_REQUIRED):
        return Verdict(UNVERIFIED, "INVALID_OUTPUT")
    reqs, sents = raw.get("requirements"), raw.get("summary_sentences")
    if not isinstance(reqs, list) or not isinstance(sents, list):
        return Verdict(UNVERIFIED, "INVALID_OUTPUT")
    if raw["answer_scope"] == REVIEW_REQUIRED:
        return Verdict(UNVERIFIED, "MODEL_REVIEW_REQUIRED")  # 근거 모순·해석 불가 — 사람 검토
    if raw["answer_scope"] == NOT_FOUND or not sents:
        return Verdict(NO_EVIDENCE, "MODEL_NOT_FOUND")
    by_no = {ln.line_no: ln for ln in lines}
    # 요구사항
    if not reqs or len(reqs) > MAX_REQUIREMENTS:
        return Verdict(UNVERIFIED, "INVALID_REQUIREMENTS")
    req_by_id = {}
    for r in reqs:
        if (not isinstance(r, dict) or not isinstance(r.get("id"), str) or _rid(r["id"]) in req_by_id
                or r.get("status") not in (FOUND, NOT_FOUND, REVIEW_REQUIRED) or not _ids(r.get("evidence_lines"))
                or len(r["evidence_lines"]) > MAX_LINES_PER_REQUIREMENT or any(i not in by_no for i in r["evidence_lines"])
                or (r["status"] == FOUND) != bool(r["evidence_lines"])):
            return Verdict(UNVERIFIED, "INVALID_REQUIREMENTS")
        req_by_id[_rid(r["id"])] = r  # v3.1: 'r1'·'R1'을 같은 id로 (대소문자·공백 무시)
    if any(r["status"] == REVIEW_REQUIRED for r in reqs):
        return Verdict(UNVERIFIED, "MODEL_REVIEW_REQUIRED")
    all_lines = {i for r in reqs for i in r["evidence_lines"]}
    if len(all_lines) > MAX_EVIDENCE_LINES:
        return Verdict(UNVERIFIED, "INVALID_EVIDENCE")
    # 요약 문장
    if len(sents) > MAX_SENTENCES:
        return Verdict(UNVERIFIED, "INVALID_SUMMARY")
    used_lines, covered, texts, checks = set(), set(), [], []
    for s in sents:
        if (not isinstance(s, dict) or not isinstance(s.get("text"), str) or not s["text"].strip()
                or len(s["text"].strip()) > MAX_SENTENCE or not _ids(s.get("evidence_lines")) or not s["evidence_lines"]
                or not isinstance(s.get("requirement_ids"), list) or not s["requirement_ids"]):
            return Verdict(UNVERIFIED, "INVALID_SUMMARY")
        rids = [_rid(x) if isinstance(x, str) else x for x in s["requirement_ids"]]
        if any(rid not in req_by_id or req_by_id[rid]["status"] != FOUND for rid in rids):
            return Verdict(UNVERIFIED, "LINK_MISMATCH")  # 없는·근거 없는 요구사항에 연결
        allowed = {i for rid in rids for i in req_by_id[rid]["evidence_lines"]}
        if not set(s["evidence_lines"]) <= allowed:
            return Verdict(UNVERIFIED, "LINK_MISMATCH")  # 문장 근거가 연결한 요구사항의 근거 밖
        ev = [by_no[i] for i in sorted(set(s["evidence_lines"]))]
        if all(ln.heading for ln in ev):
            return Verdict(UNVERIFIED, "HEADING_ONLY")
        text = s["text"].strip()
        if JUDGMENT.search(text):
            return Verdict(UNVERIFIED, "JUDGMENT_EXPRESSION")
        c = check_sentence(text, ev, lines, request_text)
        checks.append({"reason": c.reason, "detail": list(c.detail)})
        if not c.ok:
            return Verdict(UNVERIFIED, c.reason, detail={"sentence": text, "check": list(c.detail), "checks": checks})
        used_lines |= {ln.line_no for ln in ev}
        covered |= set(rids)
        texts.append(text)
    summary = " ".join(texts)
    if len(summary) > MAX_SUMMARY:
        return Verdict(UNVERIFIED, "INVALID_SUMMARY")
    # 출처: 요약이 쓴 근거 줄의 실제 소제목·페이지 (문서 순서, 중복 제거)
    sources, evidence = [], []
    for no in sorted(used_lines):
        ln = by_no[no]
        page = line_page(ln, pages)
        if page is None:
            return Verdict(UNVERIFIED, "EVIDENCE_NOT_ON_PAGE")  # 저장 청크와 PDF 원문 불일치
        evidence.append(ln)
        src = Source(ln.section.section_path, page)
        if not ln.heading and src not in sources:
            sources.append(src)
    # 범위: 모든 요구사항이 FOUND이고 요약 문장이 모두 다루면 FULL, 아니면 PARTIAL. v3.1: 모델이 PARTIAL이라 하면
    # 서버가 FULL로 올리지 않음 (모델과 서버 중 더 엄격한 쪽)
    found = {_rid(r["id"]) for r in reqs if r["status"] == FOUND}
    server_full = found == set(req_by_id) and covered >= found
    scope = FULL if server_full and raw["answer_scope"] == FULL else PARTIAL
    return Verdict(ANSWERED, None, summary, scope, tuple(sources), tuple(evidence),
                   detail={"model_scope": raw["answer_scope"], "requirements": len(reqs), "found": len(found),
                           "covered": len(covered & found), "sentences": len(texts), "checks": checks,
                           "scope_overclaim": raw["answer_scope"] == FULL and scope != FULL})


def external_transfer_approved(environ=None) -> bool:
    env = os.environ if environ is None else environ
    return (env.get(EXTERNAL_DOC_TRANSFER_ENV) or "").strip() == "approved"


class DocumentFocusService:
    """Top 5 문서마다 독립 호출. ``backend``는 ``complete(system, user, schema) -> Completion``과 ``runs_locally``, ``model``."""

    prompt_version = PROMPT_VERSION
    validator_version = VALIDATOR_VERSION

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
        v = validate_focus(raw, lines, pages, request_text)
        logger.info("document focus status=%s reason=%s model=%s latency_ms=%s", v.status, v.reason, common["model"], common["latency_ms"])
        shown = v.status == ANSWERED
        req_lines = sorted({i for r in (raw.get("requirements") or []) if isinstance(r, dict)
                            for i in (r.get("evidence_lines") or []) if isinstance(i, int) and i in {ln.line_no for ln in lines}})
        by_no = {ln.line_no: ln for ln in lines}
        first = v.sources[0] if (shown and v.sources) else None
        return DocumentFocus(
            ref, v.status, v.reason, first.section_path if first else None, first.page if first else None,
            v.summary if shown else None, "\n".join(ln.text for ln in v.evidence) if shown else None,
            v.scope if shown else None, v.sources if shown else (), **common,
            # 내부 진단 전용(평가 분석): API 응답·기록 payload·로그로 나가지 않음
            meta={"evidence_lines": req_lines,  # 모델이 요구사항에 건 모든 근거 줄 (검증 전)
                  "evidence_text": "\n".join(by_no[i].text for i in req_lines) or None,
                  "evidence_sections": sorted({by_no[i].section.label for i in req_lines}),
                  "raw": raw if isinstance(raw, dict) else None, "verdict": v.detail, "n_lines": len(lines)})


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


__all__ = ["DocumentFocus", "DocumentFocusService", "Line", "Section", "Source", "Verdict", "UNVERIFIED", "STATUSES",
           "PROMPT_VERSION", "build_lines", "build_sections", "focus_schema", "line_page", "user_message", "validate_focus",
           "focus_service_from_env", "external_transfer_approved"]
