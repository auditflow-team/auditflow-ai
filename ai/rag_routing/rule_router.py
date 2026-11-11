"""R0: 규칙 기반 질문 라우터 (외부 API 없음). SIMULATION / NOT FOR REGULATORY USE.

채택된 분류 기준(사용자가 받고 싶은 최종 출력 형태)을 표면 규칙으로 옮긴 **최소 기준선**입니다.
문항 ID·정답 라벨·특정 오류 문항을 참조하는 규칙은 없습니다. 위에서부터 처음 맞는 규칙이 결정합니다.

| 순서 | 규칙 | 결과 | 근거 (분류 기준) |
|---|---|---|---|
| 1 | DOC_LOCATION — 문서의 위치·존재·정체를 묻는 질문 ("어디 있", "어느/어떤 문서", "문서가 있나") | DOCUMENT_SEARCH | 답이 문서 자체 |
| 2 | ANSWER_VERB — 시스템에게 정보를 말하거나 가공하라는 동사 ("알려", "설명해", "정리해", "요약해", "비교해", "뽑아") | EVIDENCE_ANSWER | Top5만으로 끝나지 않음. 문서와 함께 요청해도 답이 필요(혼합 → EVIDENCE_ANSWER) |
| 3 | INFO_QUESTION — 의문사("언제·얼마·몇·무엇·뭐·어떤·어떻게·왜·누가·어느")나 의문형 어미("~나요?", "~까?", "?") | EVIDENCE_ANSWER | 사실·수치·날짜·기준을 묻는 질문 |
| 4 | RETRIEVAL_VERB — 문서를 가져오거나 보여 달라는 동사 ("가져와", "보여줘", "찾아줘", "줘", "열어") | DOCUMENT_SEARCH | 문서 자체 요청 |
| 5 | DEFAULT — 아무 규칙도 맞지 않음 | DOCUMENT_SEARCH | 기본 출력(Top5)으로 처리 |

알려진 한계 (규칙 자체의 성질, 평가 전 기록):
- 단어·어미만 봅니다. "수용기준 보여줘"(정보 요청)는 4번에 걸려 DOCUMENT_SEARCH, "CAPA 문서는 무엇인가요?"
  (문서 요청)는 1번에 안 걸리면 3번으로 EVIDENCE_ANSWER가 됩니다.
- "요약 가져와"(문서 이름)와 "요약해 줘"(작업 요청)는 동사형으로만 구분합니다(프롬프트 판단 방법 3항과 같은 원칙).
- 작성자는 Dev38 질문을 본 상태에서 이 규칙을 썼습니다. Dev38 점수는 낙관적일 수 있습니다.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

DS, EA = "DOCUMENT_SEARCH", "EVIDENCE_ANSWER"
VERSION = "rule-router-v1"

DOC_NOUN = r"(?:문서|기록|보고서|자료|파일|계획서|성적서|확인서|SOP|절차서|로그)"
RULES: tuple[tuple[str, str, re.Pattern], ...] = (
    ("DOC_LOCATION", DS, re.compile(
        r"어디(?:에|서)?\s*(?:있|볼|확인|찾|받)"
        rf"|(?:어느|어떤)\s*{DOC_NOUN}"
        rf"|{DOC_NOUN}\s*(?:가|이|은|는)?\s*(?:있나요|있어|있습니까|있을까요|등록되어\s*있)")),
    ("ANSWER_VERB", EA, re.compile(r"알려|설명해|말해|답해|정리해|요약해|비교해|계산해|뽑아")),
    ("INFO_QUESTION", EA, re.compile(r"언제|얼마|몇|무엇|뭐|어떤|어떻게|왜|누가|누구|어느|[나까]요\s*\?|니까\s*\?|\?\s*$")),
    ("RETRIEVAL_VERB", DS, re.compile(r"가져와|가져다|보여\s*줘|보여\s*주|찾아\s*줘|찾아\s*주|줘\s*$|주세요\s*$|열어")),
)
DEFAULT_RULE = ("DEFAULT", DS)


@dataclass(frozen=True)
class RuleDecision:
    route: str
    rule: str
    matched: str | None


def classify(query: str) -> RuleDecision:
    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must not be blank")
    for name, route, pattern in RULES:
        m = pattern.search(query)
        if m:
            return RuleDecision(route, name, m.group(0))
    return RuleDecision(DEFAULT_RULE[1], DEFAULT_RULE[0], None)


def describe() -> list[dict]:
    """설정 기록용 규칙 목록 (순서 = 우선순위)."""
    out = [{"priority": i + 1, "rule": n, "route": r, "pattern": p.pattern} for i, (n, r, p) in enumerate(RULES)]
    out.append({"priority": len(RULES) + 1, "rule": DEFAULT_RULE[0], "route": DEFAULT_RULE[1], "pattern": None})
    return out
