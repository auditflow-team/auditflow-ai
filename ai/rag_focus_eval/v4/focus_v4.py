"""Document Focus v4 — 문서 역할 구분 + 요청 관련 요약 + 다중 소제목·페이지 출처. 담당: 최윤지. SIMULATION / NOT FOR REGULATORY USE.

**실험 전용 (브랜치 ``exp/focus-v4``, main 미병합, 기본 비활성).** v3 모듈(``rag_service.document_focus``)은 바꾸지 않고
본문 복원(``build_sections``/``build_lines``), 줄→페이지(``line_page``), 경계 표시를 그대로 재사용합니다.

문서마다(Top 5 각각, 문서당 모델 1회):
1. 모델: 질문의 대상 표현·식별자, 이 문서가 무엇에 관한 문서인지 보여 주는 줄, **문서 역할**(5종), 요구사항별 근거 줄,
   요약 문장(직접 답변 DIRECT / 참고 정보 REFERENCE), 범위를 JSON으로 냅니다. 소제목·페이지·근거 원문은 쓰지 않습니다.
2. 서버(결정적): 역할을 **확인하거나 더 보수적인 쪽으로만** 바꿉니다(올리지 않음). 문장마다 그 문장의 근거 줄로 검증하고
   (s1 관계 검사 + v4 추가 검사: 빈 체크박스·예시 표시·구버전·승인 상태), 출처(소제목·페이지)를 원문에서 정합니다.
   한 문장이라도 실패하면 그 문서 요약 전체를 보류합니다(``UNVERIFIED``).

역할은 "요청과 이 문서의 관계"를 보여 주는 **검색 보조 표시**이며 증빙 적격성·QA 판단·공개 승인이 아닙니다 (CLAUDE.md §14).

최종 상태 (문서당 하나):
- ``ANSWERED``  검증된 내용 표시. ``role`` = TARGET_RECORD | SUPPORTING_REFERENCE | REVIEW_REQUIRED(확인 가능한 사실만) | TARGET_MISMATCH(불일치 안내)
- ``NO_EVIDENCE``  "이 문서에서 요청과 관련된 근거를 확인하지 못했습니다." (role INSUFFICIENT_EVIDENCE, 출처 없음, 원본 링크 유지)
- ``HOLD``  대상 관계를 확인하지 못해 판단 보류 (role REVIEW_REQUIRED, 표시할 사실 없음)
- ``UNVERIFIED``  검증 실패 — 요약을 보이지 않음 / ``UNAVAILABLE``  호출 전 차단·오류
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import hashlib
import json
import logging
import re
import time

from rag_service.answer import ANSWERED, JUDGMENT, NO_EVIDENCE, UNAVAILABLE, Completion
from rag_service.document_focus import (FOUND, FULL, NOT_FOUND, PARTIAL, REVIEW_REQUIRED as REQ_REVIEW, UNVERIFIED,
                                        Line, Source, boundary_marker, build_lines, build_sections, line_page,
                                        sections_are_unambiguous)
from rag_service import focus_checks as FC
from rag_focus_eval import validator_v3s as S

logger = logging.getLogger(__name__)

PROMPT_VERSION = "document-focus-v4"
VALIDATOR_VERSION = "focus-validator-v4.0"  # = s1 문장 검사 + v4 추가 검사 + 역할 확인 규칙
HOLD = "HOLD"
STATUSES = (ANSWERED, NO_EVIDENCE, HOLD, UNVERIFIED, UNAVAILABLE)

TARGET_RECORD, SUPPORTING_REFERENCE, TARGET_MISMATCH = "TARGET_RECORD", "SUPPORTING_REFERENCE", "TARGET_MISMATCH"
INSUFFICIENT_EVIDENCE, REVIEW_REQUIRED = "INSUFFICIENT_EVIDENCE", "REVIEW_REQUIRED"
ROLES = (TARGET_RECORD, SUPPORTING_REFERENCE, TARGET_MISMATCH, INSUFFICIENT_EVIDENCE, REVIEW_REQUIRED)
DIRECT, REFERENCE = "DIRECT", "REFERENCE"

NO_EVIDENCE_MESSAGE = "이 문서에서 요청과 관련된 근거를 확인하지 못했습니다."
HOLD_MESSAGE = "이 문서가 질문 대상과 같은지 확인하지 못해 요약을 보류합니다. 원문을 직접 확인하세요."
UNVERIFIED_MESSAGE = "근거 검증을 통과하지 못해 이 문서의 요약을 표시하지 않습니다. 원문을 직접 확인하세요."
REFERENCE_PREFIX = "(참고) "

MAX_REQUIREMENTS, MAX_LINES_PER_REQUIREMENT, MAX_EVIDENCE_LINES = 6, 15, 30  # v3.1과 같음
MAX_SENTENCES, MAX_SENTENCE, MAX_SUMMARY = 5, 200, 450
MAX_IDENTITY_LINES = 5
MAX_KEY, MAX_QUESTION_VALUE, MAX_DOCUMENT_VALUE = 40, 40, 60
IDENTITY_HEAD = 30  # 문서 상태(구버전 등)를 찾는 머리 부분 줄 수

CODE = re.compile(r"[A-Z][A-Z0-9]{0,9}(?:-[A-Z0-9]{1,10})+")  # L-2507, RM-17, DEV-2507-03, CAPA-2514-01 …
CURRENT_Q = re.compile(r"현행\s*본?|최신\s*(개정|판|본)|현재\s*(시행|유효|개정|판|본)")
SUPERSEDED = re.compile(r"구버전|과거\s*버전|유효기간이?\s*종료|이전\s*개정본?|폐지(된|됨)|대체(된|됨)\s*(문서|개정|버전)")
CURRENT_CLAIM = re.compile(r"현행|최신\s*(개정|판|본)|현재\s*(시행|유효|적용)")
CHECKED_MARK = re.compile(r"[■☑☒✓✔]|\[\s*[xXvV]\s*\]")
NOT_SELECTED = re.compile(r"미기재|미선택|선택되지|체크되지|표시되지|빈\s*칸|비어|공란|선택지|양식|판정란|중\s*하나")
PROCEDURE_DOC = re.compile(r"SOP-|절차")  # 예시 표시 검사는 절차서의 예시에만 (합성 기록 문서는 실제 값에도 '예시'를 붙임)
EXAMPLE_MARK = re.compile(r"예시|예\)|예:|e\.g\.")
EXAMPLE_KEEP = re.compile(r"예시|예로|예를|예\)|예컨대")
APPROVAL_CLAIM = re.compile(r"승인\s*(됐|되었|완료|받았|을\s*받았|일은|날짜는|일자는)|승인했")
APPROVAL_PENDING = re.compile(r"승인\s*(예정|전|대기)|미승인|검토\s*중|서명\s*(전|예정|공란)|□\s*승인")

SYSTEM_PROMPT = """당신은 제약 GMP 감사 문서의 근거 추출 및 요약 엔진입니다(합성 데이터 시뮬레이션).
임무: 사용자의 감사 요청(질문)에 대해, 제공된 **문서 1건**이 질문과 어떤 관계인지 먼저 판단하고, 그 관계에 맞게 확인 가능한 사실만 요약합니다.
검색 결과 상위 문서가 모두 질문의 대상 문서는 아닙니다. 외부 지식, 추측, 다른 문서 내용으로 빈칸을 채우지 않습니다.
본문은 줄 번호(L1, L2, …)가 붙어 있고, "=== 소제목: … ===" 줄은 소제목 경계 표시입니다(번호 없음, 근거로 고를 수 없음).

[1. 대상 확인]
1. target.descriptor: 질문이 묻는 대상(사건·기록·제품·Lot·문서·개정 등)을 가리키는 표현을 질문에서 **그대로** 옮깁니다(최대 40자).
   target.keys: 질문에 실제로 적힌 식별자(예: Lot 번호, 자재 코드, 문서 번호)만 그대로 옮깁니다. 없으면 빈 배열입니다.
2. document_identity.lines: 이 문서가 무엇에 관한 문서인지(문서명·문서번호·사건번호·제품·Lot·개정·현재 상태) 보여 주는 줄 번호(1~5개).
   document_identity.keys: 그 줄에 적힌 식별자를 그대로 옮깁니다.

[2. 문서 역할 — document_role 하나]
- TARGET_RECORD: 이 문서가 질문이 묻는 바로 그 대상(같은 사건·기록·Lot·문서·개정)에 관한 문서이고, 질문에 답하는 근거가 있음.
- SUPPORTING_REFERENCE: 질문의 대상 자체는 아니지만, 질문과 관련된 절차·기준·계획·배경 정보가 있음 (예: 결과를 묻는데 계획서, 사건을 묻는데 일반 절차서).
- TARGET_MISMATCH: 질문이 묻는 것과 같은 종류의 문서이지만 **다른** 사건·CAPA·제품·Lot·문서·개정에 관한 것이어서, 이 문서의 값이 질문의 답이 될 수 없음.
  mismatch.question_value에 질문 속 대상 표현(질문 그대로), mismatch.document_value에 이 문서의 대상 표현(그 줄 그대로), mismatch.line에 그 줄 번호를 적습니다.
- INSUFFICIENT_EVIDENCE: 질문과 관련된 근거가 이 문서에 없음.
- REVIEW_REQUIRED: 관련 내용은 있지만 이 문서가 질문 대상과 같은지 문서만으로 판단할 수 없음.
TARGET_MISMATCH가 아니면 mismatch는 question_value·document_value를 빈 문자열, line을 0으로 둡니다.

[3. 근거 탐색] (TARGET_MISMATCH·INSUFFICIENT_EVIDENCE이면 requirements·summary_sentences는 빈 배열, answer_scope는 NOT_FOUND)
1. 질문을 확인해야 할 사실 단위(요구사항, 1~6개)로 나눕니다. 각 요구사항은 질문에 실제로 있는 것만 씁니다.
2. 문서 전체를 탐색해 요구사항마다 직접 대응하는 근거 줄 번호를 찾습니다. 근거가 여러 소제목에 나뉘어 있으면 모두 모읍니다.
3. 표 값을 근거로 쓸 때는 그 값의 행 줄과 열 이름이 있는 머리글 줄을 함께 근거 줄로 고릅니다.

[4. 요약 생성]
1. summary_sentences의 각 문장은 그 문장의 evidence_lines에서 직접 확인되는 사실만 씁니다. 문장마다 근거 줄과 요구사항을 연결합니다.
2. kind: 질문에 대한 직접 답이면 DIRECT, 절차·기준·계획·배경 설명이면 REFERENCE. SUPPORTING_REFERENCE 문서의 문장은 모두 REFERENCE이며,
   "이 절차는 …", "계획서에는 …"처럼 문서 성격이 드러나게 쓰고, 실제 수행·기록·승인 사실처럼 쓰지 않습니다.
3. 원문의 숫자·단위·날짜·식별자·상태·부정 표현을 그대로 보존합니다. 줄 번호·소제목 이름·"문서에 따르면" 같은 출처 설명은 쓰지 않습니다.
4. 엄격히 구분합니다: 목표값·설정값·허용 기준 ↔ 실제값·측정값 / 계획·예정 ↔ 실제 수행 기록 / 현행 개정 ↔ 이전 개정·구버전 /
   문서 ID·관련 문서 ID ↔ 검체·시료·장비 ID / 승인 절차 설명 ↔ 실제 승인 사실.
5. 빈 체크박스(□)는 선택된 결과가 아닙니다. "□ 적합 □ 보류"처럼 표시만 있으면 판정 결과로 쓰지 않습니다.
6. "예시"로 표시된 값은 "예시"임을 문장에 남깁니다. 구버전·이전 개정 문서를 현행본이라 부르지 않습니다.
7. 원문에 없는 인과관계, 승인 여부, 적합 판정, 일정, 담당자를 추론하지 않습니다. 근거가 부족한 요구사항은 NOT_FOUND로 둡니다.
8. 간결하게(문장 1~5개, 문장당 200자 이내) 쓰되 질문의 핵심 요구를 빠뜨리지 않습니다.

[상태] answer_scope: 모든 요구사항의 근거가 확인되면 FULL, 일부만이면 PARTIAL, 직접 근거가 없으면 NOT_FOUND,
근거가 서로 모순되거나 해석할 수 없으면 REVIEW_REQUIRED. NOT_FOUND·REVIEW_REQUIRED이면 summary_sentences는 빈 배열입니다.
적격성·승인 여부·제출/공개/사용 가능 여부·규제 적합성을 판단하거나 권고하지 않습니다."""

REMINDER = ("[확인] 먼저 이 문서가 질문 대상과 같은 대상인지 판단하고(document_role), 요약 문장마다 그 문장의 evidence_lines에 적힌 값과 사실만 씁니다. "
            "다른 대상 문서의 값은 요약하지 않습니다. 빈 체크박스·예시·구버전·계획값을 실제 결과로 쓰지 않습니다. 근거가 없으면 INSUFFICIENT_EVIDENCE입니다.")


def focus_schema_v4() -> dict:
    """OpenAI ``response_format`` (Ollama는 ``json_schema.schema``를 ``format``으로). 모든 칸 필수 (strict)."""
    s = lambda: {"type": "string"}
    ints = lambda: {"type": "array", "items": {"type": "integer"}}
    obj = lambda props: {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}
    req = obj({"id": s(), "text": s(), "status": {"type": "string", "enum": [FOUND, NOT_FOUND, REQ_REVIEW]}, "evidence_lines": ints()})
    sent = obj({"text": s(), "kind": {"type": "string", "enum": [DIRECT, REFERENCE]},
                "requirement_ids": {"type": "array", "items": s()}, "evidence_lines": ints()})
    return {"type": "json_schema", "json_schema": {"name": "document_focus_v4", "strict": True, "schema": obj({
        "target": obj({"descriptor": s(), "keys": {"type": "array", "items": s()}}),
        "document_identity": obj({"lines": ints(), "keys": {"type": "array", "items": s()}}),
        "document_role": {"type": "string", "enum": list(ROLES)},
        "mismatch": obj({"question_value": s(), "document_value": s(), "line": {"type": "integer"}}),
        "requirements": {"type": "array", "items": req},
        "summary_sentences": {"type": "array", "items": sent},
        "answer_scope": {"type": "string", "enum": [FULL, PARTIAL, NOT_FOUND, REQ_REVIEW]}})}}


def user_message_v4(request_text: str, title: str, lines: list[Line]) -> str:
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


def prompt_sha256(system: str, user: str, schema: dict) -> str:
    """렌더링된 실제 입력의 지문 (Qwen 재현 시 문서마다 같은지 확인)."""
    blob = json.dumps({"system": system, "user": user, "schema": schema}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def contract_fingerprint() -> str:
    """프롬프트·스키마·검증 상수·검사 규칙(정규식)의 해시 — GPT·Qwen이 같은 계약을 썼는지 확인."""
    consts = [MAX_REQUIREMENTS, MAX_LINES_PER_REQUIREMENT, MAX_EVIDENCE_LINES, MAX_SENTENCES, MAX_SENTENCE, MAX_SUMMARY,
              MAX_IDENTITY_LINES, MAX_KEY, MAX_QUESTION_VALUE, MAX_DOCUMENT_VALUE, IDENTITY_HEAD]
    pats = [p.pattern for p in (CODE, CURRENT_Q, SUPERSEDED, CURRENT_CLAIM, CHECKED_MARK, NOT_SELECTED, EXAMPLE_MARK,
                                EXAMPLE_KEEP, APPROVAL_CLAIM, APPROVAL_PENDING, PROCEDURE_DOC)]
    import inspect  # 검사 함수 본문도 계약에 포함 (규칙을 바꾸면 지문이 바뀜)
    pats += [inspect.getsource(f) for f in (extra_checks, _result_claim, validate_focus_v4, server_code_mismatch,
                                            superseded_marker, mismatch_note, version_note)]
    blob = json.dumps([PROMPT_VERSION, VALIDATOR_VERSION, SYSTEM_PROMPT, REMINDER, focus_schema_v4(), consts, pats,
                       NO_EVIDENCE_MESSAGE, HOLD_MESSAGE, REFERENCE_PREFIX], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


# ----------------------------------------------------------------------------- 검증 결과

@dataclass(frozen=True)
class SentenceOut:
    text: str
    kind: str
    sources: tuple  # tuple[Source]
    lines: tuple  # 근거 줄 번호


@dataclass(frozen=True)
class VerdictV4:
    status: str
    reason: str | None = None
    role: str | None = None  # 서버가 확정한 역할 (ANSWERED·NO_EVIDENCE·HOLD일 때)
    summary: str | None = None  # 화면 문자열 (REFERENCE 문장 앞에 "(참고) ")
    sentences: tuple = ()  # tuple[SentenceOut]
    scope: str | None = None
    sources: tuple = ()  # 문서 단위 출처 (문장 출처의 합, 문서 순서)
    role_sources: tuple = ()  # 역할 판단(불일치 안내)의 출처
    evidence: tuple = ()  # tuple[Line]
    detail: dict = field(default_factory=dict)


def _sq(t: str) -> str:
    return re.sub(r"\s+", "", t or "")


def _ids(v) -> bool:
    return isinstance(v, list) and all(isinstance(i, int) and not isinstance(i, bool) for i in v)


def _rid(v: str) -> str:
    return v.strip().upper()


def _family(code: str) -> str:
    return code.split("-", 1)[0]


def server_code_mismatch(request_text: str, lines: list[Line]):
    """질문 속 식별자(코드)가 문서에 없고, 같은 계열(접두어)의 다른 코드가 문서에 있으면 (질문 코드, 문서 코드, 줄)."""
    doc = "\n".join(ln.text for ln in lines)
    for q in dict.fromkeys(CODE.findall(request_text)):
        if q in doc:
            continue
        fam = _family(q)
        for ln in lines:
            for c in CODE.findall(ln.text):
                if _family(c) == fam and c != q and c.count("-") == q.count("-"):
                    return q, c, ln
    return None


def request_codes_absent(request_text: str, lines: list[Line]) -> list[str]:
    doc = "\n".join(ln.text for ln in lines)
    return [q for q in dict.fromkeys(CODE.findall(request_text)) if q not in doc]


def superseded_marker(lines: list[Line]):
    """문서 머리 부분(``IDENTITY_HEAD``줄)에 구버전·유효기간 종료 표시가 있으면 (표시 문구, 줄)."""
    for ln in lines[:IDENTITY_HEAD]:
        m = SUPERSEDED.search(ln.text)
        if m:
            return m.group(0), ln
    return None


def mismatch_note(question_value: str, document_value: str) -> str:
    """불일치 안내 — 서버 틀 문장. 두 값 모두 원문(질문·문서 줄)에 글자 그대로 있는 것만 넣음."""
    return f"이 문서의 대상은 '{document_value}'로, 질문의 '{question_value}'와 다릅니다."


def version_note(question_value: str, document_value: str) -> str:
    return f"질문은 '{question_value}'을(를) 묻지만, 이 문서에는 '{document_value}'로 표시되어 있습니다."


# ----------------------------------------------------------------------------- 문장 검사

def _result_claim(option: str, sentence: str) -> bool:
    """선택지 낱말을 '결과'로 단정하는가 ("판정 상태는 적합", "적합으로 판정", "적합입니다"). 글자만 겹치는 경우("확인표")는 아님."""
    o = re.escape(option)
    return bool(re.search(rf"(판정|결과|상태)\S*\s*{o}(?![가-힣])", sentence)
                or re.search(rf"(?<![가-힣]){o}\s*(이었|였|입니다|이다|이며|으로\s*(판정|확인|표시|기록)|로\s*(판정|확인|표시|기록)|됨|되었|됐)", sentence))


def is_procedure_document(lines: list[Line]) -> bool:
    return any(PROCEDURE_DOC.search(ln.text) for ln in lines[:5])


def extra_checks(sentence: str, evidence: list[Line], lines: list[Line], request_text: str, *, superseded,
                 procedure_doc: bool = False) -> FC.SentenceCheck:
    """v4 추가 검사 (s1 다음에 적용): 빈 체크박스·(절차서) 예시 표시 삭제·구버전을 현행으로·승인 상태."""
    # X1 빈 체크박스를 결과로 단정
    if not NOT_SELECTED.search(sentence):
        for ln in evidence:
            if "□" not in ln.text or CHECKED_MARK.search(ln.text):
                continue
            parts = ln.text.split("□")
            after = [p.strip().split("/")[0].strip() for p in parts[1:]]  # "□ 적합 □ 보류" 꼴의 선택지
            for o in after:
                if len(o) >= 2 and _result_claim(o, sentence):
                    return FC.SentenceCheck(False, "CHECKBOX_UNMARKED", (o,))
            before = [parts[i].strip().split("/")[-1].split(":")[-1].strip() for i in range(len(parts) - 1)
                      if not parts[i + 1].strip() or parts[i + 1].strip().startswith("/")]  # "항목 □ /" 꼴 (빈 확인란)
            for o in before:
                if len(o) >= 2 and _sq(o) in _sq(sentence) and S.RECORD_CLAIM.search(sentence):
                    return FC.SentenceCheck(False, "CHECKBOX_UNMARKED", (o,))
    # X2 절차서 예시 값에서 '예시' 표시를 지움 (질문이 예시를 묻는 경우는 제외)
    if procedure_doc and not EXAMPLE_MARK.search(request_text) and not EXAMPLE_KEEP.search(sentence):
        for ln in evidence:
            if EXAMPLE_MARK.search(ln.text):
                nums = [t for t in FC.NUMBER.findall(ln.text) if len(t) >= 2]
                hit = [t for t in nums if t in sentence]
                if hit:
                    return FC.SentenceCheck(False, "EXAMPLE_MARKER_DROPPED", (hit[0],))
    # X3 구버전 문서를 현행으로 (문장이 스스로 구버전·이전 개정이라고 밝히면 통과)
    if superseded is not None and CURRENT_CLAIM.search(sentence) and not SUPERSEDED.search(sentence):
        return FC.SentenceCheck(False, "SUPERSEDED_AS_CURRENT", (superseded[0],))
    # X4 승인 대기·미승인을 승인 사실로
    if APPROVAL_CLAIM.search(sentence):
        ev = " ".join(ln.text for ln in evidence)
        if APPROVAL_PENDING.search(ev):
            return FC.SentenceCheck(False, "APPROVAL_STATUS_MISMATCH", (APPROVAL_PENDING.search(ev).group(0),))
    return FC.SentenceCheck(True)


def check_sentence_v4(sentence, evidence, lines, request_text, *, superseded, procedure_doc=False) -> FC.SentenceCheck:
    c = S.check_sentence_s(sentence, evidence, lines, request_text, variant="s1")
    if not c.ok:
        return c
    return extra_checks(sentence, evidence, lines, request_text, superseded=superseded, procedure_doc=procedure_doc)


# ----------------------------------------------------------------------------- 검증

def _resolve_sources(line_nos, by_no, pages):
    out = []
    for no in sorted(set(line_nos)):
        ln = by_no[no]
        page = line_page(ln, pages)
        if page is None:
            return None
        src = Source(ln.section.section_path, page)
        if not ln.heading and src not in out:
            out.append(src)
    return tuple(out)


def _mismatch_verdict(qv, dv, line, by_no, pages, reason, note_fn=mismatch_note, detail=None) -> VerdictV4:
    srcs = _resolve_sources([line.line_no], by_no, pages)
    if srcs is None:
        return VerdictV4(UNVERIFIED, "EVIDENCE_NOT_ON_PAGE", detail=detail or {})
    return VerdictV4(ANSWERED, reason, TARGET_MISMATCH, note_fn(qv, dv), (), None, (), srcs, (line,), detail=detail or {})


def validate_focus_v4(raw, lines: list[Line], pages, request_text: str) -> VerdictV4:
    """모델 JSON → v4 검증 결과 (결정적). 역할은 확인 또는 보수적으로만 변경. 문장 하나라도 실패하면 UNVERIFIED."""
    if not isinstance(raw, dict) or raw.get("document_role") not in ROLES \
            or raw.get("answer_scope") not in (FULL, PARTIAL, NOT_FOUND, REQ_REVIEW):
        return VerdictV4(UNVERIFIED, "INVALID_OUTPUT")
    by_no = {ln.line_no: ln for ln in lines}
    doc_sq = _sq("\n".join(ln.text for ln in lines))
    req_sq = _sq(request_text)
    model_role = raw["document_role"]
    detail = {"model_role": model_role}

    # 1) 문서 정체 (모델 제시 → 원문 대조, 맞지 않는 키는 버림 — 판정에는 쓰지 않고 기록만)
    ident = raw.get("document_identity") if isinstance(raw.get("document_identity"), dict) else {}
    id_lines = [i for i in (ident.get("lines") or []) if isinstance(i, int) and i in by_no][:MAX_IDENTITY_LINES]
    id_keys = [k for k in (ident.get("keys") or []) if isinstance(k, str) and 0 < len(k) <= MAX_KEY
               and any(_sq(k) in _sq(by_no[i].text) for i in id_lines)]
    tgt = raw.get("target") if isinstance(raw.get("target"), dict) else {}
    t_keys = [k for k in (tgt.get("keys") or []) if isinstance(k, str) and 0 < len(k) <= MAX_KEY and _sq(k) in req_sq]
    detail.update({"identity_lines": id_lines, "identity_keys_verified": id_keys, "target_keys_verified": t_keys})

    # 2) 서버 역할 규칙 (모델 역할보다 먼저 — 확정된 불일치는 내용 요약을 내지 않음)
    code_mm = server_code_mismatch(request_text, lines)
    if code_mm:
        q, c, ln = code_mm
        return _mismatch_verdict(q, c, ln, by_no, pages, "SERVER_CODE_MISMATCH", detail={**detail, "server_rule": "CODE"})
    sup = superseded_marker(lines)
    cq = CURRENT_Q.search(request_text)
    if sup and cq:
        return _mismatch_verdict(cq.group(0), sup[0], sup[1], by_no, pages, "SERVER_SUPERSEDED_VERSION", version_note,
                                 detail={**detail, "server_rule": "VERSION"})

    # 3) 모델 역할별 처리
    if model_role == INSUFFICIENT_EVIDENCE:
        return VerdictV4(NO_EVIDENCE, "MODEL_INSUFFICIENT_EVIDENCE", INSUFFICIENT_EVIDENCE, detail=detail)
    if model_role == TARGET_MISMATCH:
        mm = raw.get("mismatch") if isinstance(raw.get("mismatch"), dict) else {}
        qv, dv, li = mm.get("question_value"), mm.get("document_value"), mm.get("line")
        ok = (isinstance(qv, str) and isinstance(dv, str) and isinstance(li, int) and li in by_no
              and 2 <= len(qv.strip()) <= MAX_QUESTION_VALUE and 2 <= len(dv.strip()) <= MAX_DOCUMENT_VALUE
              and _sq(qv) in req_sq and _sq(dv) in _sq(by_no[li].text) and _sq(qv) != _sq(dv)
              and _sq(qv) not in doc_sq)  # 질문 대상 표현이 문서 어디에도 없을 때만 '다름'을 확인된 것으로 봄
        if not ok:
            return VerdictV4(HOLD, "MISMATCH_UNCONFIRMED", REVIEW_REQUIRED, detail=detail)
        return _mismatch_verdict(qv.strip(), dv.strip(), by_no[li], by_no, pages, "MODEL_TARGET_MISMATCH", detail=detail)

    role = model_role
    absent = request_codes_absent(request_text, lines)
    if role == TARGET_RECORD and absent:
        role, detail["downgrade"] = REVIEW_REQUIRED, f"TARGET_KEY_ABSENT:{','.join(absent)}"

    if raw["answer_scope"] == REQ_REVIEW:
        return VerdictV4(HOLD, "MODEL_REVIEW_REQUIRED", REVIEW_REQUIRED, detail=detail)
    reqs, sents = raw.get("requirements"), raw.get("summary_sentences")
    if not isinstance(reqs, list) or not isinstance(sents, list):
        return VerdictV4(UNVERIFIED, "INVALID_OUTPUT", detail=detail)
    if raw["answer_scope"] == NOT_FOUND or not sents:
        if role == REVIEW_REQUIRED:
            return VerdictV4(HOLD, "MODEL_REVIEW_NO_FACTS", REVIEW_REQUIRED, detail=detail)
        return VerdictV4(NO_EVIDENCE, "MODEL_NOT_FOUND", INSUFFICIENT_EVIDENCE, detail=detail)

    # 4) 요구사항 (v3.1과 같은 규칙)
    if not reqs or len(reqs) > MAX_REQUIREMENTS:
        return VerdictV4(UNVERIFIED, "INVALID_REQUIREMENTS", detail=detail)
    req_by_id = {}
    for r in reqs:
        if (not isinstance(r, dict) or not isinstance(r.get("id"), str) or _rid(r["id"]) in req_by_id
                or r.get("status") not in (FOUND, NOT_FOUND, REQ_REVIEW) or not _ids(r.get("evidence_lines"))
                or len(r["evidence_lines"]) > MAX_LINES_PER_REQUIREMENT or any(i not in by_no for i in r["evidence_lines"])
                or (r["status"] == FOUND) != bool(r["evidence_lines"])):
            return VerdictV4(UNVERIFIED, "INVALID_REQUIREMENTS", detail=detail)
        req_by_id[_rid(r["id"])] = r
    if any(r["status"] == REQ_REVIEW for r in reqs):
        return VerdictV4(HOLD, "MODEL_REVIEW_REQUIRED", REVIEW_REQUIRED, detail=detail)
    if len({i for r in reqs for i in r["evidence_lines"]}) > MAX_EVIDENCE_LINES:
        return VerdictV4(UNVERIFIED, "INVALID_EVIDENCE", detail=detail)

    # 5) 문장 (문장마다 자기 근거 줄로 검사, 역할과 문장 종류의 일치)
    if len(sents) > MAX_SENTENCES:
        return VerdictV4(UNVERIFIED, "INVALID_SUMMARY", detail=detail)
    out_sents, used, covered, checks = [], set(), set(), []
    proc = is_procedure_document(lines)
    for s in sents:
        if (not isinstance(s, dict) or not isinstance(s.get("text"), str) or not s["text"].strip()
                or len(s["text"].strip()) > MAX_SENTENCE or not _ids(s.get("evidence_lines")) or not s["evidence_lines"]
                or not isinstance(s.get("requirement_ids"), list) or not s["requirement_ids"]
                or s.get("kind") not in (DIRECT, REFERENCE)):
            return VerdictV4(UNVERIFIED, "INVALID_SUMMARY", detail=detail)
        rids = [_rid(x) if isinstance(x, str) else x for x in s["requirement_ids"]]
        if any(rid not in req_by_id or req_by_id[rid]["status"] != FOUND for rid in rids):
            return VerdictV4(UNVERIFIED, "LINK_MISMATCH", detail=detail)
        allowed = {i for rid in rids for i in req_by_id[rid]["evidence_lines"]}
        if not set(s["evidence_lines"]) <= allowed:
            return VerdictV4(UNVERIFIED, "LINK_MISMATCH", detail=detail)
        ev = [by_no[i] for i in sorted(set(s["evidence_lines"]))]
        if all(ln.heading for ln in ev):
            return VerdictV4(UNVERIFIED, "HEADING_ONLY", detail=detail)
        text, kind = s["text"].strip(), s["kind"]
        if role == SUPPORTING_REFERENCE and kind != REFERENCE:
            return VerdictV4(UNVERIFIED, "ROLE_KIND_MISMATCH", detail={**detail, "sentence": text})
        if kind == REFERENCE and S.RECORD_CLAIM.search(text):
            return VerdictV4(UNVERIFIED, "REFERENCE_AS_RECORD", detail={**detail, "sentence": text})
        if JUDGMENT.search(text):
            return VerdictV4(UNVERIFIED, "JUDGMENT_EXPRESSION", detail={**detail, "sentence": text})
        c = check_sentence_v4(text, ev, lines, request_text, superseded=sup, procedure_doc=proc)
        checks.append({"reason": c.reason, "detail": list(c.detail)})
        if not c.ok:
            return VerdictV4(UNVERIFIED, c.reason, detail={**detail, "sentence": text, "check": list(c.detail), "checks": checks})
        srcs = _resolve_sources([ln.line_no for ln in ev], by_no, pages)
        if srcs is None:
            return VerdictV4(UNVERIFIED, "EVIDENCE_NOT_ON_PAGE", detail=detail)
        if not srcs:  # 근거가 모두 소제목 줄 (HEADING_ONLY에서 걸러지지만 방어)
            return VerdictV4(UNVERIFIED, "NO_SOURCE", detail=detail)
        out_sents.append(SentenceOut(text, kind, srcs, tuple(ln.line_no for ln in ev)))
        used |= {ln.line_no for ln in ev}
        covered |= set(rids)
    plain = " ".join(x.text for x in out_sents)
    if len(plain) > MAX_SUMMARY:
        return VerdictV4(UNVERIFIED, "INVALID_SUMMARY", detail=detail)
    summary = " ".join((REFERENCE_PREFIX + x.text) if x.kind == REFERENCE else x.text for x in out_sents)
    doc_sources = _resolve_sources(used, by_no, pages) or ()  # 문서 순서 (근거 줄 번호 순), 중복 제거
    found = {_rid(r["id"]) for r in reqs if r["status"] == FOUND}
    server_full = found == set(req_by_id) and covered >= found
    scope = FULL if (server_full and raw["answer_scope"] == FULL and role == TARGET_RECORD) else PARTIAL
    return VerdictV4(ANSWERED, None, role, summary, tuple(out_sents), scope, doc_sources, (),
                     tuple(by_no[i] for i in sorted(used)),
                     detail={**detail, "requirements": len(reqs), "found": len(found), "covered": len(covered & found),
                             "sentences": len(out_sents), "checks": checks,
                             "scope_overclaim": raw["answer_scope"] == FULL and scope != FULL})


# ----------------------------------------------------------------------------- 서비스

@dataclass(frozen=True)
class DocumentFocusV4:
    document: object
    status: str
    reason: str | None = None
    role: str | None = None
    message: str | None = None  # 화면 문구 (요약 또는 고정 안내)
    summary: str | None = None
    sentences: tuple = ()
    answer_scope: str | None = None
    sources: tuple = ()
    role_sources: tuple = ()
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: float | None = None
    finish_reason: str | None = None
    prompt_sha256: str | None = None
    prompt_chars: int | None = None
    meta: dict = field(default_factory=dict)


def display_message(v: VerdictV4) -> str | None:
    if v.status == ANSWERED:
        return v.summary
    return {NO_EVIDENCE: NO_EVIDENCE_MESSAGE, HOLD: HOLD_MESSAGE, UNVERIFIED: UNVERIFIED_MESSAGE}.get(v.status)


class DocumentFocusServiceV4:
    """Top 5 문서마다 독립 호출. ``backend.complete(system, user, schema) -> Completion``, ``runs_locally``, ``model``.
    외부 백엔드(``runs_locally``가 True가 아님)는 ``external_transfer_approved``가 아니면 호출 전에 ``UNAVAILABLE``."""

    prompt_version, validator_version = PROMPT_VERSION, VALIDATOR_VERSION

    def __init__(self, backend, *, external_transfer_approved: bool = False, max_parallel: int = 1, backend_name: str = "",
                 expected_prompts: dict | None = None):
        self.backend, self.max_parallel = backend, max(1, int(max_parallel))
        self.external_ok, self.backend_name = external_transfer_approved, backend_name
        self.expected_prompts = expected_prompts  # {(item, doc_key): sha256} — 동결된 입력과 다르면 호출하지 않음

    @property
    def model(self):
        return getattr(self.backend, "model", None)

    def transfer_allowed(self) -> bool:
        return getattr(self.backend, "runs_locally", None) is True or self.external_ok

    def run(self, chunks, page_source, request_text, hits, allowed_document_ids, *, item_id: str | None = None):
        allowed = set(allowed_document_ids or ())
        jobs = [(h, chunks, page_source, request_text, allowed, item_id) for h in hits]
        if self.max_parallel > 1 and len(jobs) > 1:
            with ThreadPoolExecutor(max_workers=min(self.max_parallel, len(jobs))) as pool:
                return tuple(pool.map(lambda j: self._one(*j), jobs))
        return tuple(self._one(*j) for j in jobs)

    def _one(self, hit, chunks, page_source, request_text, allowed, item_id) -> DocumentFocusV4:
        ref = hit.document
        if ref.document_id not in allowed:
            return DocumentFocusV4(ref, UNAVAILABLE, "OUTSIDE_ACL")
        sections = build_sections(chunks, ref)
        lines = build_lines(sections)
        if not lines:
            return DocumentFocusV4(ref, UNAVAILABLE, "DOCUMENT_VERSION_MISMATCH")
        if not sections_are_unambiguous(sections):
            return DocumentFocusV4(ref, UNAVAILABLE, "AMBIGUOUS_SECTIONS")
        user = user_message_v4(request_text, hit.title, lines)
        schema = focus_schema_v4()
        psha = prompt_sha256(SYSTEM_PROMPT, user, schema)
        pchars = len(SYSTEM_PROMPT) + len(user)
        if self.expected_prompts is not None:
            want = self.expected_prompts.get((item_id, getattr(hit, "doc_key", None)))
            if want != psha:
                return DocumentFocusV4(ref, UNAVAILABLE, "PROMPT_NOT_FROZEN", prompt_sha256=psha, prompt_chars=pchars)
        if not self.transfer_allowed():
            return DocumentFocusV4(ref, UNAVAILABLE, "EXTERNAL_DOC_TRANSFER_BLOCKED", prompt_sha256=psha, prompt_chars=pchars)
        try:
            pages = page_source(ref)
        except Exception:  # noqa: BLE001
            logger.warning("document focus v4: page source failed")
            return DocumentFocusV4(ref, UNAVAILABLE, "PAGE_SOURCE_ERROR", prompt_sha256=psha, prompt_chars=pchars)
        t0 = time.perf_counter()
        try:
            out: Completion = self.backend.complete(SYSTEM_PROMPT, user, schema)
        except Exception as exc:  # noqa: BLE001
            logger.warning("document focus v4 model error: %s", type(exc).__name__)
            return DocumentFocusV4(ref, UNAVAILABLE, "MODEL_ERROR", model=self.model, prompt_sha256=psha, prompt_chars=pchars,
                                   latency_ms=round((time.perf_counter() - t0) * 1000, 1))
        common = {"model": out.model or self.model, "input_tokens": out.input_tokens, "output_tokens": out.output_tokens,
                  "latency_ms": round((time.perf_counter() - t0) * 1000, 1), "finish_reason": out.finish_reason,
                  "prompt_sha256": psha, "prompt_chars": pchars}
        if out.refusal:
            return DocumentFocusV4(ref, UNVERIFIED, "MODEL_REFUSAL", **common)
        if out.finish_reason != "stop":
            return DocumentFocusV4(ref, UNVERIFIED, "INCOMPLETE_OUTPUT", **common, meta={"raw_text_len": len(out.content or "")})
        try:
            raw = json.loads(out.content or "")
        except ValueError:
            return DocumentFocusV4(ref, UNVERIFIED, "INVALID_OUTPUT", **common)
        v = validate_focus_v4(raw, lines, pages, request_text)
        logger.info("document focus v4 status=%s reason=%s role=%s", v.status, v.reason, v.role)
        shown = v.status == ANSWERED
        return DocumentFocusV4(
            ref, v.status, v.reason, v.role, display_message(v), v.summary if shown else None,
            v.sentences if shown else (), v.scope if shown else None, v.sources if shown else (),
            v.role_sources if shown else (), **common,
            meta={"raw": raw if isinstance(raw, dict) else None, "verdict": v.detail, "n_lines": len(lines),
                  "evidence_text": "\n".join(ln.text for ln in v.evidence) if shown else None})


__all__ = ["DocumentFocusServiceV4", "DocumentFocusV4", "VerdictV4", "SentenceOut", "ROLES", "STATUSES", "HOLD",
           "TARGET_RECORD", "SUPPORTING_REFERENCE", "TARGET_MISMATCH", "INSUFFICIENT_EVIDENCE", "REVIEW_REQUIRED",
           "DIRECT", "REFERENCE", "PROMPT_VERSION", "VALIDATOR_VERSION", "SYSTEM_PROMPT", "REMINDER",
           "focus_schema_v4", "user_message_v4", "validate_focus_v4", "check_sentence_v4", "extra_checks",
           "server_code_mismatch", "superseded_marker", "prompt_sha256", "contract_fingerprint",
           "NO_EVIDENCE_MESSAGE", "HOLD_MESSAGE", "UNVERIFIED_MESSAGE", "build_lines", "build_sections"]
