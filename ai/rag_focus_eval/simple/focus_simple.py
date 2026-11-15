"""Document Focus Simple — 문서별 "관련 내용 유무 + 요약 + 근거 줄 번호" (실험 전용). 담당: 최윤지. SIMULATION / NOT FOR REGULATORY USE.

브랜치 ``exp/focus-v4`` 안의 새 실험 버전(``document-focus-simple-1``). v3(`rag_service.document_focus`)·v4(`rag_focus_eval.v4`)는 바꾸지 않고
본문 줄 복원·줄→페이지·문장 검사 함수만 재사용합니다. 역할 분류(5종·A/B/C)는 출력에 없습니다.

문서마다(Top 5 각각, 문서당 모델 1회):
- 모델: ``has_related_content``(bool) + ``summary_sentences[{text, evidence_lines}]``. 관련 내용이 없으면 false + 빈 배열.
- 서버: 문장마다 그 문장의 근거 줄로 검증 → 통과한 문장만 표시하고, 출처(실제 소제목·PDF 페이지)를 문장별로 정합니다.
  실패한 문장은 화면에 내지 않습니다(빠진 문장이 있으면 ``partial``). 역할 규칙으로 문서를 다시 막지 않습니다.

화면 (문서마다, Top 5 다섯 개 모두 표시·원본 링크 항상 유지):
- ``SUMMARY``     검증된 요약 문장 + 문장별 출처
- ``NO_RELATED``  "이 문서에서 요청과 관련된 내용을 찾을 수 없습니다." (요약·출처 없음)
- ``UNVERIFIED``  관련 내용이 있다고 했지만 검증을 통과한 문장이 없음 → 요약 미표시 (근거 없는 내용을 보이지 않음)
- ``UNAVAILABLE`` 호출 전 차단·모델 오류
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import hashlib
import inspect
import json
import logging
import re
import time

from rag_service.answer import JUDGMENT, UNAVAILABLE, Completion
from rag_service.document_focus import (Line, Source, boundary_marker, build_lines, build_sections, line_page,
                                        sections_are_unambiguous)
from rag_service import focus_checks as FC
from rag_focus_eval import validator_v3s as S
from rag_focus_eval.v4 import focus_v4 as V4

logger = logging.getLogger(__name__)

PROMPT_VERSION = "document-focus-simple-1"
VALIDATOR_VERSION = "focus-validator-simple-1.1"  # s1 문장 검사 + v4 추가 검사(체크박스·절차서 예시·구버전·승인) + 대상 귀속 검사
# 1.1 (2026-11-15, GPT 사전 테스트 후·전체 실행 전, 사용자 결정): 문장 속 식별자 코드가 문서 머리말(HEAD_LINES줄)에 있으면 그 코드만 근거로 인정
#     (모델이 프롬프트 지시대로 대상 Lot을 밝히며 머리말 줄을 근거로 달지 않아 정상 문장이 막힘 — G104 DOC-107·091). 숫자·낱말 검사는 그대로.
HEAD_LINES = 10
SUMMARY, NO_RELATED, UNVERIFIED = "SUMMARY", "NO_RELATED", "UNVERIFIED"
STATUSES = (SUMMARY, NO_RELATED, UNVERIFIED, UNAVAILABLE)
NO_RELATED_MESSAGE = "이 문서에서 요청과 관련된 내용을 찾을 수 없습니다."
UNVERIFIED_MESSAGE = "이 문서의 요약을 원문 근거로 확인하지 못해 표시하지 않습니다. 원문을 직접 확인하세요."

MAX_SENTENCES, MAX_SENTENCE, MAX_SUMMARY, MAX_LINES_PER_SENTENCE = 6, 200, 600, 15
NOT_APPLICABLE = re.compile(r"해당\s*없음")

SYSTEM_PROMPT = """당신은 제약 GMP 감사 문서의 근거 요약 엔진입니다(합성 데이터 시뮬레이션).
사용자의 요청(질문)과 문서 **1건**을 받습니다. 이 문서에 요청과 관련된 내용이 있는지 판단하고, 있으면 관련된 부분만 정확하게 요약합니다.
외부 지식, 추측, 다른 문서의 내용으로 빈칸을 채우지 않습니다.
본문은 줄 번호(L1, L2, …)가 붙어 있고, "=== 소제목: … ===" 줄은 소제목 경계 표시입니다(번호 없음, 근거로 고를 수 없음).

[판단]
- has_related_content: 요청과 관련된 내용(직접적인 답, 또는 같은 주제의 기준·절차·계획·기록 등 관련 내용)이 문서에 있으면 true, 없으면 false.
- 직접적인 정답이 아니어도 관련 내용이면 요약합니다. 관련 내용이 없으면 false로 두고 summary_sentences는 빈 배열입니다.

[요약 — summary_sentences, 1~6문장, 문장당 200자 이내]
1. 각 문장에는 그 문장을 뒷받침하는 원문 줄 번호(evidence_lines)를 붙입니다. 여러 줄·여러 소제목을 쓸 수 있습니다.
   문장은 그 evidence_lines에 적힌 사실만 씁니다. 표 값을 쓸 때는 값이 있는 행 줄과 열 이름이 있는 머리글 줄을 함께 붙입니다.
2. 원문의 숫자·단위·날짜·식별자·상태·부정 표현을 그대로 보존합니다. 질문에만 있는 표현(대상 이름·속성·시점)을 원문 값에 붙이지 않습니다.
3. 이 문서가 요청과 **다른** 사건·CAPA·제품·Lot·시험·문서·개정에 관한 것이면, 문장에 그 대상(문서에 적힌 식별자나 이름)을 밝혀
   그 대상의 내용임을 분명히 씁니다. 다른 대상의 값을 요청 대상의 값처럼 쓰지 않습니다.
4. 엄격히 구분합니다: 목표값·설정값·기준값 ↔ 실제값·측정값 / 예시값 ↔ 실제 기록값 / 계획·예정 ↔ 실제 수행 /
   현행 개정 ↔ 이전 개정·구버전 / 문서 ID·관련 문서 ID ↔ 검체·시료·장비 ID / 승인 절차 설명 ↔ 실제 승인 사실.
5. 빈 체크박스(□)는 선택된 결과가 아닙니다. "예시"로 표시된 값은 예시임을 남깁니다. 구버전 문서를 현행본이라 부르지 않습니다.
6. 원문에 없는 인과관계, 승인 여부, 적합 판정, 일정, 담당자를 추론하지 않습니다. 줄 번호·소제목 이름·"문서에 따르면" 같은 출처 설명은 쓰지 않습니다.
적격성·승인 여부·제출/공개/사용 가능 여부·규제 적합성을 판단하거나 권고하지 않습니다."""

REMINDER = ("[확인] 관련 내용이 있으면 그 부분만 요약하고 문장마다 근거 줄 번호를 붙입니다. 다른 대상의 내용이면 그 대상을 밝힙니다. "
            "관련 내용이 없으면 has_related_content=false, summary_sentences=[]입니다.")


def schema() -> dict:
    sent = {"type": "object", "additionalProperties": False, "required": ["text", "evidence_lines"],
            "properties": {"text": {"type": "string"}, "evidence_lines": {"type": "array", "items": {"type": "integer"}}}}
    return {"type": "json_schema", "json_schema": {"name": "document_focus_simple", "strict": True, "schema": {
        "type": "object", "additionalProperties": False, "required": ["has_related_content", "summary_sentences"],
        "properties": {"has_related_content": {"type": "boolean"}, "summary_sentences": {"type": "array", "items": sent}}}}}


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


def prompt_sha256(system: str, user: str, sch: dict) -> str:
    return hashlib.sha256(json.dumps({"system": system, "user": user, "schema": sch}, ensure_ascii=False, sort_keys=True)
                          .encode("utf-8")).hexdigest()


# ----------------------------------------------------------------------------- 검증

def superseded_marker(lines):
    """문서 머리(30줄)의 구버전·유효기간 종료 표시. 같은 줄에 '해당 없음'이면 아님 (v4.0 오탐 수정)."""
    for ln in lines[:V4.IDENTITY_HEAD]:
        m = V4.SUPERSEDED.search(ln.text)
        if m and not NOT_APPLICABLE.search(ln.text):
            return m.group(0), ln
    return None


def target_attribution(sentence: str, request_text: str, lines: list[Line]) -> FC.SentenceCheck:
    """질문 코드(L-2507 등)가 문서에 없고 같은 계열의 다른 코드가 문서에 있으면(=다른 대상 문서), 값이 든 문장은
    그 문서의 대상 코드를 밝혀야 함. 밝히지 않으면 다른 대상의 값을 요청 대상의 값처럼 쓴 것으로 봄."""
    mm = V4.server_code_mismatch(request_text, lines)
    if mm is None:
        return FC.SentenceCheck(True)
    q, _c, _ln = mm
    doc_codes = {c for ln in lines for c in V4.CODE.findall(ln.text) if V4._family(c) == V4._family(q)}
    if FC.NUMBER.search(sentence) and not any(c in sentence for c in doc_codes):
        return FC.SentenceCheck(False, "TARGET_NOT_STATED", (q, sorted(doc_codes)[:3]))
    if q in sentence:
        return FC.SentenceCheck(False, "WRONG_TARGET_CODE", (q,))  # 문서에 없는 질문 코드를 문장에 붙임
    return FC.SentenceCheck(True)


def head_identifiers_only(sentence: str, evidence, lines) -> str:
    """(1.1) 근거 줄에는 없지만 문서 머리말에 있는 식별자 코드를 문장 검사용 문자열에서만 뺌 — 그 코드는 문서 정체로 확인된 것.
    다른 숫자·낱말은 그대로 근거 줄로 검사. 질문에만 있고 문서에 없는 코드는 빼지 않음(그대로 UNSUPPORTED_FACT)."""
    ev = " ".join(ln.text for ln in evidence)
    head = " ".join(ln.text for ln in lines[:HEAD_LINES])
    out = sentence
    for code in sorted(set(V4.CODE.findall(sentence)), key=len, reverse=True):
        if code not in ev and code in head:
            out = out.replace(code, "")
    return out


def check_sentence(sentence, evidence, lines, request_text, *, superseded, procedure_doc) -> FC.SentenceCheck:
    checked = head_identifiers_only(sentence, evidence, lines)
    for c in (S.check_sentence_s(checked, evidence, lines, request_text, variant="s1"),):
        if not c.ok:
            return c
    c = V4.extra_checks(sentence, evidence, lines, request_text, superseded=superseded, procedure_doc=procedure_doc)
    if not c.ok:
        return c
    return target_attribution(sentence, request_text, lines)


def _ids(v) -> bool:
    return isinstance(v, list) and all(isinstance(i, int) and not isinstance(i, bool) for i in v)


def _sources(nos, by_no, pages):
    out = []
    for no in sorted(set(nos)):
        ln = by_no[no]
        page = line_page(ln, pages)
        if page is None:
            return None
        src = Source(ln.section.section_path, page)
        if not ln.heading and src not in out:
            out.append(src)
    return out


@dataclass(frozen=True)
class Verdict:
    status: str
    reason: str | None = None
    message: str | None = None
    sentences: tuple = ()  # tuple[dict(text, lines, sources)]
    sources: tuple = ()  # 문서 단위 출처 (문장 출처의 합, 문서 순서)
    partial: bool = False
    dropped: tuple = ()  # tuple[dict(text, reason)] — 내부 진단 (화면에 내지 않음)


def validate(raw, lines: list[Line], pages, request_text: str) -> Verdict:
    if (not isinstance(raw, dict) or not isinstance(raw.get("has_related_content"), bool)
            or not isinstance(raw.get("summary_sentences"), list)):
        return Verdict(UNVERIFIED, "INVALID_OUTPUT", UNVERIFIED_MESSAGE)
    sents = raw["summary_sentences"]
    if not raw["has_related_content"]:
        if sents:
            return Verdict(UNVERIFIED, "CONTRADICTORY_OUTPUT", UNVERIFIED_MESSAGE)  # 관련 없음인데 요약 — 보이지 않음
        return Verdict(NO_RELATED, None, NO_RELATED_MESSAGE)
    if not sents:
        return Verdict(UNVERIFIED, "RELATED_WITHOUT_SUMMARY", UNVERIFIED_MESSAGE)
    by_no = {ln.line_no: ln for ln in lines}
    sup = superseded_marker(lines)
    proc = V4.is_procedure_document(lines)
    kept, dropped = [], []
    for s in sents:
        text = s.get("text").strip() if isinstance(s, dict) and isinstance(s.get("text"), str) else ""

        def drop(reason, text=text):
            dropped.append({"text": text or None, "reason": reason})
        if len(kept) + len(dropped) >= MAX_SENTENCES:
            drop("TOO_MANY_SENTENCES"); continue
        if (not text or len(text) > MAX_SENTENCE or not _ids(s.get("evidence_lines")) or not s["evidence_lines"]
                or len(set(s["evidence_lines"])) > MAX_LINES_PER_SENTENCE or any(i not in by_no for i in s["evidence_lines"])):
            drop("INVALID_SENTENCE"); continue
        ev = [by_no[i] for i in sorted(set(s["evidence_lines"]))]
        if all(ln.heading for ln in ev):
            drop("HEADING_ONLY"); continue
        if JUDGMENT.search(text):
            drop("JUDGMENT_EXPRESSION"); continue
        c = check_sentence(text, ev, lines, request_text, superseded=sup, procedure_doc=proc)
        if not c.ok:
            drop(c.reason); continue
        srcs = _sources([ln.line_no for ln in ev], by_no, pages)
        if srcs is None:
            drop("EVIDENCE_NOT_ON_PAGE"); continue
        if not srcs:
            drop("NO_SOURCE"); continue
        if sum(len(k["text"]) for k in kept) + len(text) > MAX_SUMMARY:
            drop("SUMMARY_TOO_LONG"); continue
        kept.append({"text": text, "lines": [ln.line_no for ln in ev], "sources": [[x.section_path, x.page] for x in srcs]})
    if not kept:
        return Verdict(UNVERIFIED, "ALL_SENTENCES_FAILED", UNVERIFIED_MESSAGE, dropped=tuple(dropped))
    used = sorted({i for k in kept for i in k["lines"]})
    doc_sources = _sources(used, by_no, pages) or []
    return Verdict(SUMMARY, None, " ".join(k["text"] for k in kept), tuple(kept),
                   tuple([x.section_path, x.page] for x in doc_sources), bool(dropped), tuple(dropped))


def contract_fingerprint() -> str:
    from rag_focus_eval.v4 import backends_v4 as B
    srcs = [inspect.getsource(f) for f in (validate, check_sentence, head_identifiers_only, target_attribution, superseded_marker, _sources,
                                           V4.extra_checks, V4._result_claim, V4.server_code_mismatch, V4.is_procedure_document,
                                           S.check_sentence_s, S._relation_checks, S.evidence_relations, FC.check_sentence)]
    pats = [p.pattern for p in (V4.CODE, V4.SUPERSEDED, V4.CURRENT_CLAIM, V4.CHECKED_MARK, V4.NOT_SELECTED, V4.EXAMPLE_MARK,
                                V4.EXAMPLE_KEEP, V4.APPROVAL_CLAIM, V4.APPROVAL_PENDING, V4.PROCEDURE_DOC, NOT_APPLICABLE)]
    blob = json.dumps([PROMPT_VERSION, VALIDATOR_VERSION, SYSTEM_PROMPT, REMINDER, schema(), srcs, pats, B.GENERATION,
                       [MAX_SENTENCES, MAX_SENTENCE, MAX_SUMMARY, MAX_LINES_PER_SENTENCE, HEAD_LINES], NO_RELATED_MESSAGE, UNVERIFIED_MESSAGE],
                      ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


# ----------------------------------------------------------------------------- 서비스

@dataclass(frozen=True)
class DocResult:
    document: object
    status: str
    reason: str | None = None
    message: str | None = None
    sentences: tuple = ()
    sources: tuple = ()
    partial: bool = False
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: float | None = None
    finish_reason: str | None = None
    prompt_sha256: str | None = None
    prompt_chars: int | None = None
    meta: dict = field(default_factory=dict)


class Service:
    """Top 5 문서마다 독립 호출. 외부 백엔드는 승인 스위치 없이는 호출 전에 UNAVAILABLE. 동결 입력과 다르면 호출 안 함."""

    prompt_version, validator_version = PROMPT_VERSION, VALIDATOR_VERSION

    def __init__(self, backend, *, external_transfer_approved=False, max_parallel=1, expected_prompts=None):
        self.backend, self.external_ok = backend, external_transfer_approved
        self.max_parallel, self.expected_prompts = max(1, int(max_parallel)), expected_prompts

    @property
    def model(self):
        return getattr(self.backend, "model", None)

    def transfer_allowed(self):
        return getattr(self.backend, "runs_locally", None) is True or self.external_ok

    def run(self, chunks, page_source, request_text, hits, allowed_document_ids, *, item_id=None):
        allowed = set(allowed_document_ids or ())
        jobs = [(h, chunks, page_source, request_text, allowed, item_id) for h in hits]
        if self.max_parallel > 1 and len(jobs) > 1:
            with ThreadPoolExecutor(max_workers=min(self.max_parallel, len(jobs))) as pool:
                return tuple(pool.map(lambda j: self._one(*j), jobs))
        return tuple(self._one(*j) for j in jobs)

    def _one(self, hit, chunks, page_source, request_text, allowed, item_id) -> DocResult:
        ref = hit.document
        if ref.document_id not in allowed:
            return DocResult(ref, UNAVAILABLE, "OUTSIDE_ACL")
        sections = build_sections(chunks, ref)
        lines = build_lines(sections)
        if not lines:
            return DocResult(ref, UNAVAILABLE, "DOCUMENT_VERSION_MISMATCH")
        if not sections_are_unambiguous(sections):
            return DocResult(ref, UNAVAILABLE, "AMBIGUOUS_SECTIONS")
        user, sch = user_message(request_text, hit.title, lines), schema()
        psha, pchars = prompt_sha256(SYSTEM_PROMPT, user, sch), len(SYSTEM_PROMPT) + len(user)
        if self.expected_prompts is not None and self.expected_prompts.get((item_id, getattr(hit, "doc_key", None))) != psha:
            return DocResult(ref, UNAVAILABLE, "PROMPT_NOT_FROZEN", prompt_sha256=psha, prompt_chars=pchars)
        if not self.transfer_allowed():
            return DocResult(ref, UNAVAILABLE, "EXTERNAL_DOC_TRANSFER_BLOCKED", prompt_sha256=psha, prompt_chars=pchars)
        try:
            pages = page_source(ref)
        except Exception:  # noqa: BLE001
            return DocResult(ref, UNAVAILABLE, "PAGE_SOURCE_ERROR", prompt_sha256=psha, prompt_chars=pchars)
        t0 = time.perf_counter()
        try:
            out: Completion = self.backend.complete(SYSTEM_PROMPT, user, sch)
        except Exception as exc:  # noqa: BLE001
            logger.warning("document focus simple model error: %s", type(exc).__name__)
            return DocResult(ref, UNAVAILABLE, "MODEL_ERROR", model=self.model, prompt_sha256=psha, prompt_chars=pchars,
                             latency_ms=round((time.perf_counter() - t0) * 1000, 1))
        common = {"model": out.model or self.model, "input_tokens": out.input_tokens, "output_tokens": out.output_tokens,
                  "latency_ms": round((time.perf_counter() - t0) * 1000, 1), "finish_reason": out.finish_reason,
                  "prompt_sha256": psha, "prompt_chars": pchars}
        if out.refusal:
            return DocResult(ref, UNVERIFIED, "MODEL_REFUSAL", UNVERIFIED_MESSAGE, **common)
        if out.finish_reason != "stop":
            return DocResult(ref, UNVERIFIED, "INCOMPLETE_OUTPUT", UNVERIFIED_MESSAGE, **common)
        try:
            raw = json.loads(out.content or "")
        except ValueError:
            return DocResult(ref, UNVERIFIED, "INVALID_OUTPUT", UNVERIFIED_MESSAGE, **common)
        v = validate(raw, lines, pages, request_text)
        by_no = {ln.line_no: ln for ln in lines}
        return DocResult(ref, v.status, v.reason, v.message, v.sentences, v.sources, v.partial, **common,
                         meta={"raw": raw if isinstance(raw, dict) else None, "dropped": list(v.dropped), "n_lines": len(lines),
                               "evidence_text": "\n".join(by_no[i].text for i in sorted({i for k in v.sentences for i in k["lines"]})) or None})


__all__ = ["Service", "DocResult", "Verdict", "validate", "check_sentence", "target_attribution", "superseded_marker", "schema",
           "user_message", "prompt_sha256", "contract_fingerprint", "SYSTEM_PROMPT", "REMINDER", "PROMPT_VERSION",
           "VALIDATOR_VERSION", "SUMMARY", "NO_RELATED", "UNVERIFIED", "STATUSES", "NO_RELATED_MESSAGE", "UNVERIFIED_MESSAGE",
           "build_lines", "build_sections"]
