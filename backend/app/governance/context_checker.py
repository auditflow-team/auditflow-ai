"""Context Checker — 문서 본문에서 첨부·원자료 누락을 찾습니다 (Rule Engine 일부, 담당: 신예림).

메타데이터만으로는 알 수 없는 '본문에 적힌 누락 상태'를 판정합니다. 판정 결과는 DOC_MISSING(BLOCKING)입니다.
(필수 첨부 누락·원자료 일부 누락 → DOC_MISSING: 더미 데이터 README §5, 2026-11-05 확정)

입력은 **본문 텍스트**입니다. PDF를 직접 읽지 않습니다.
- 본문 텍스트를 어디서 받을지(검색 파서의 추출 결과 등)는 최윤지와 협의 중입니다 (TBD).
- 그래서 파서와 상관없이 문자열만 받는 순수 함수로 둡니다. 새 라이브러리도 추가하지 않습니다.

판정 원칙
- 절차·조건 설명("누락된 경우에는 …", "누락 여부를 확인")은 누락이 아닙니다.
  **현재 상태를 단정하는 문장**만 잡습니다 ("누락 1건", "완전성은 실패다", "일부가 누락되어").
- 걸린 문장을 finding 메시지에 그대로 남깁니다. 사람이 근거를 바로 확인할 수 있게 하기 위해서입니다.
- 규칙은 정규식으로 명시합니다. LLM은 쓰지 않습니다 (contracts §0-3).

주의: 아래 규칙은 더미 데이터 109건을 **본 뒤에** 만들었고, 누락 문서는 3건뿐입니다.
평가 수치를 처음 보는 데이터에서의 성능으로 보면 안 됩니다 (docs/context-checker.md).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Protocol

from app.db.enums import RuleErrorCode
from app.governance.rule_engine import DocRef, Finding, _finding

CONTEXT_RULE_SET_VERSION = "2026.11.11-context-draft2"


@dataclass(frozen=True)
class ContextRule:
    rule_id: str
    description: str
    pattern: re.Pattern[str]


CONTEXT_RULES: tuple[ContextRule, ...] = (
    ContextRule(
        "CTX-01",
        "누락 건수가 1건 이상으로 적혀 있음 (0건은 누락 없음)",
        # 쌍점("누락: 2건")·한글 수사("누락 두 건")도 같은 뜻 — 2026-11-11 추가 (오류 주입 2회차 결과)
        re.compile(r"누락\s*[:：]?\s*(?:[1-9]\d*|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)\s*건"),
    ),
    ContextRule(
        "CTX-02",
        "완전성 판정이 실패·부적합으로 적혀 있음",
        re.compile(r"완전성\s*(?:검토|판정|점검)?\s*[은는]\s*(?:실패|부적합)"),
    ),
    ContextRule(
        "CTX-03",
        "무언가가 누락된 상태라고 단정함 (조건문 '누락된 경우'는 제외)",
        re.compile(r"(?:일부가|일부|[이가])\s*누락(?:되어|된\s*상태)"),
    ),
)

_SNIPPET = 30  # 근거 문장으로 남길 앞뒤 글자 수


def normalize(text: str) -> str:
    """줄바꿈·연속 공백을 공백 하나로 바꿉니다 (추출기마다 줄바꿈 위치가 달라서)."""
    return re.sub(r"\s+", " ", text).strip()


def _missing_text(ref: DocRef, why: str) -> Finding:
    return _finding(RuleErrorCode.POTENTIAL_GAP, "CTX-00", ref, f"{why} 첨부·원자료 누락 여부를 사람이 확인해야 합니다")


def _evidence(rule: ContextRule, body: str, m: re.Match, where: str) -> str:
    start, end = max(0, m.start() - _SNIPPET), min(len(body), m.end() + _SNIPPET)
    return f"본문에 누락 상태가 적혀 있습니다 ({rule.description}, {where}): …{body[start:end]}…"


# 과거에 있던 누락이 보완됐다고 적은 문장("이전 개정본에서는 누락 1건이 있었으나 보완되었다")은 현재 상태가 아닙니다.
# 다만 "1건만 보완", "아직 보완되지 않았다"처럼 남은 누락이 있으면 그대로 막습니다.
# 문장만 보고 '보완 완료'를 확정할 수는 없으므로 통과가 아니라 POTENTIAL_GAP(WARNING, CTX-04)으로 사람 확인에 넘깁니다.
_RESOLVED = re.compile(r"보완\s*(?:되었|됐|됨|완료|하였|했)")
_REMAINING = re.compile(r"일부만|건만|아직|미보완|남아|않았|않음|않은")
_SENTENCE_END = re.compile(r"[.!?。]\s")
_SENTENCE_MAX = 80  # 문장 끝 표시가 없는 표·목록에서 다른 문장까지 보지 않도록 앞뒤 최대 글자 수


def _sentence(body: str, m: re.Match) -> str:
    lo = max(0, m.start() - _SENTENCE_MAX)
    before = [e.end() for e in _SENTENCE_END.finditer(body, lo, m.start())]
    start = before[-1] if before else lo
    after = _SENTENCE_END.search(body, m.end(), min(len(body), m.end() + _SENTENCE_MAX))
    end = after.start() + 1 if after else min(len(body), m.end() + _SENTENCE_MAX)
    return body[start:end]


def _is_resolved_history(body: str, m: re.Match) -> bool:
    sentence = _sentence(body, m)
    return bool(_RESOLVED.search(sentence)) and not _REMAINING.search(sentence)


def _judge(rule: ContextRule, body: str) -> tuple[bool, re.Match] | None:
    """(현재 누락인가, 근거) — 걸린 곳마다 보고, 현재 누락이 하나라도 있으면 그것을 근거로 씁니다."""
    history = None
    for m in rule.pattern.finditer(body):
        if not _is_resolved_history(body, m):
            return True, m
        history = history or m
    return (False, history) if history is not None else None


def _rule_finding(rule: ContextRule, ref: DocRef, body: str, current: bool, m: re.Match, where: str) -> Finding:
    if current:
        return _finding(RuleErrorCode.DOC_MISSING, rule.rule_id, ref, _evidence(rule, body, m, where))
    start, end = max(0, m.start() - _SNIPPET), min(len(body), m.end() + _SNIPPET)
    return _finding(
        RuleErrorCode.POTENTIAL_GAP, "CTX-04", ref,
        f"본문에 과거 누락이 보완됐다고 적혀 있습니다 ({rule.rule_id}, {where}). 지금 빠진 것이 없는지 사람이 확인해야 합니다: …{body[start:end]}…",
    )  # fmt: skip


def check_document_text(ref: DocRef, text: str) -> list[Finding]:
    """문서 1건의 본문을 검사합니다. 규칙마다 처음 걸린 곳 하나만 finding으로 냅니다.

    본문이 비어 있으면 판정할 근거가 없으므로 통과시키지 않고 POTENTIAL_GAP(WARNING)을 냅니다 (fail-closed).
    """
    body = normalize(text)
    if not body:
        return [_missing_text(ref, "본문 텍스트가 없어")]
    findings = []
    for rule in CONTEXT_RULES:
        if (hit := _judge(rule, body)) is not None:
            findings.append(_rule_finding(rule, ref, body, *hit, "본문"))
    return findings


# ---------------------------------------------------------------------------
# 검색 파서(최윤지)와의 연결: get_document_pages(ref) -> list[ParsedPage]  (2026-11-05 합의)
#   - text는 원문 추출 텍스트만 (색인용 Contextual 문맥 제외)
#   - 해시 불일치·미파싱이면 빈 리스트가 아니라 오류
#   - page는 1부터 오름차순, 표 안 텍스트 포함, 미리 파싱한 결과를 읽음
# 파서 코드에 의존하지 않도록, 필요한 속성만 Protocol로 적습니다.
# ---------------------------------------------------------------------------


class DocRefLike(Protocol):
    document_id: object
    version: str
    sha256: str | None


class ParsedPageLike(Protocol):
    document: DocRefLike
    page: int
    text: str
    parser_version: str


PageSource = Callable[[DocRef], Sequence[ParsedPageLike]]


def _same_ref(a: DocRefLike, b: DocRefLike) -> bool:
    return (a.document_id, a.version, a.sha256) == (b.document_id, b.version, b.sha256)


def check_pages(ref: DocRef, pages: Sequence[ParsedPageLike]) -> list[Finding]:
    """페이지 목록으로 문서 1건을 검사합니다. 근거에 페이지 번호를 남깁니다.

    페이지마다 먼저 찾고, 페이지에서 못 찾은 규칙은 이어 붙인 본문에서 한 번 더 찾습니다
    (문장이 페이지 경계에서 잘린 경우).
    """
    if any(not _same_ref(p.document, ref) for p in pages):
        return [_missing_text(ref, "요청한 문서 버전(ID·버전·해시)과 다른 파싱 결과가 섞여 있어")]
    bodies = [(p.page, normalize(p.text)) for p in sorted(pages, key=lambda p: p.page)]
    if not any(body for _, body in bodies):
        return [_missing_text(ref, "본문 텍스트가 없어")]
    findings = []
    for rule in CONTEXT_RULES:
        hits = [(no, body, j) for no, body in bodies if (j := _judge(rule, body)) is not None]
        joined = " ".join(body for _, body in bodies)
        if not any(j[0] for _, _, j in hits) and (j := _judge(rule, joined)) is not None and (j[0] or not hits):
            hits.insert(0, (None, joined, j))  # 페이지 경계에서 잘린 문장
        hit = next((h for h in hits if h[2][0]), hits[0] if hits else None)  # 현재 누락을 먼저
        if hit is not None:
            no, body, (current, m) = hit
            where = f"p.{no}" if no is not None else "페이지 경계"
            findings.append(_rule_finding(rule, ref, body, current, m, where))
    return findings


@dataclass(frozen=True)
class ContextRun:
    findings: tuple[Finding, ...]
    status: str  # "RUN" | "NOT_CONNECTED"
    parser_versions: dict[str, list[str]]  # document_id → 파서 버전 (VALIDATION_RUN 기록용)
    unavailable: tuple[str, ...]  # 파서 오류로 본문을 받지 못한 document_id


def run_context_checks(refs: Iterable[DocRef], page_source: PageSource | None) -> ContextRun:
    """제출된 문서마다 본문 검사를 합니다.

    page_source가 없으면(파서 미연결) 본문 검사를 하지 못한 것이므로 조용히 넘어가지 않고
    POTENTIAL_GAP(WARNING, CTX-NA) 1건을 남깁니다 (status=NOT_CONNECTED). — 2026-11-05 유수환 요청
    파서가 오류를 내면(해시 불일치·미파싱 등) 통과시키지 않고 POTENTIAL_GAP으로 남깁니다.
    WARNING은 진행을 막지 않습니다. 본문에 적힌 누락을 BLOCKING으로 막으려면 파서가 연결돼야 합니다.
    """
    refs = list(refs)
    if page_source is None:
        if not refs:
            return ContextRun((), "NOT_CONNECTED", {}, ())
        gap = _finding(
            RuleErrorCode.POTENTIAL_GAP, "CTX-NA", None,
            "본문 검사(파서)가 연결되지 않아 첨부·원자료 누락 여부를 확인하지 못했습니다. 사람이 확인해야 합니다",
        )  # fmt: skip
        return ContextRun((gap,), "NOT_CONNECTED", {}, ())
    findings, versions, unavailable = [], {}, []
    for ref in refs:
        try:
            pages = page_source(ref)
        except Exception as exc:  # 파서 오류 종류는 파서 구현에서 정함 → 종류와 상관없이 판정 보류
            unavailable.append(str(ref.document_id))
            findings.append(_missing_text(ref, f"본문을 받지 못해({type(exc).__name__}: {exc})"))
            continue
        versions[str(ref.document_id)] = sorted({p.parser_version for p in pages})
        findings.extend(check_pages(ref, pages))
    return ContextRun(tuple(findings), "RUN", versions, tuple(unavailable))
