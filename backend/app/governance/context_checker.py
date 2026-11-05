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
from dataclasses import dataclass

from app.db.enums import RuleErrorCode
from app.governance.rule_engine import DocRef, Finding, _finding

CONTEXT_RULE_SET_VERSION = "2026.11.05-context-draft"


@dataclass(frozen=True)
class ContextRule:
    rule_id: str
    description: str
    pattern: re.Pattern[str]


CONTEXT_RULES: tuple[ContextRule, ...] = (
    ContextRule(
        "CTX-01",
        "누락 건수가 1건 이상으로 적혀 있음 (0건은 누락 없음)",
        re.compile(r"누락\s*[1-9]\d*\s*건"),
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


def check_document_text(ref: DocRef, text: str) -> list[Finding]:
    """문서 1건의 본문을 검사합니다. 규칙마다 처음 걸린 곳 하나만 finding으로 냅니다.

    본문이 비어 있으면 판정할 근거가 없으므로 통과시키지 않고 POTENTIAL_GAP(WARNING)을 냅니다 (fail-closed).
    """
    body = normalize(text)
    if not body:
        return [
            _finding(
                RuleErrorCode.POTENTIAL_GAP, "CTX-00", ref,
                "본문 텍스트가 없어 첨부·원자료 누락 여부를 확인할 수 없습니다. 사람이 확인해야 합니다",
            )  # fmt: skip
        ]
    findings = []
    for rule in CONTEXT_RULES:
        m = rule.pattern.search(body)
        if m is None:
            continue
        start, end = max(0, m.start() - _SNIPPET), min(len(body), m.end() + _SNIPPET)
        findings.append(
            _finding(
                RuleErrorCode.DOC_MISSING, rule.rule_id, ref,
                f"본문에 누락 상태가 적혀 있습니다 ({rule.description}): …{body[start:end]}…",
            )  # fmt: skip
        )
    return findings
