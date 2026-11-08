"""X7 pointwise full-document relevance prompt + output schema. Frozen before query selection (PROMPT_VERSION).

No Gold label, relevant-document list, hard negative, expected route or X6 Document Profile is given to the model.
The model grades relevance to the query only; it never decides GMP eligibility, approval or regulatory compliance.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

PROMPT_VERSION = "x7-pointwise-v1"

SYSTEM_PROMPT = """너는 검색 후보 문서가 사용자 질문과 얼마나 관련 있는지 평가하는 평가자다.
한 문서의 PDF 전체 원문(페이지별)과 질문이 주어진다. 문서 원문만 근거로 관련성 등급을 매긴다.

관련성 등급 (질문 기준):
- 3: 질문이 묻는 정보(값·날짜·기준·결과·판단·조치 등)를 이 문서 원문이 직접 담고 있다.
     질문이 특정 기록·결과·계획·절차·성적서를 찾는다면, 이 문서가 바로 그 기록·결과·계획·절차·성적서 자체다.
- 2: 질문에 답하는 데 도움이 되는 내용이 원문에 있지만, 질문이 요구하는 핵심 정보나 그 문서 자체는 아니다.
     (예: 같은 업무의 다른 단계 기록, 일반 절차·기준, 요약·상호참조, 다른 Lot·다른 버전에 관한 같은 종류의 내용)
- 1: 같은 주제·용어·식별자가 등장하지만 질문에 답하는 내용은 없다.
- 0: 질문과 관련이 없다.

규칙:
1. 원문만 사용한다. 외부 지식이나 추측으로 보완하지 않는다.
2. 문서가 어떤 기록·시험·승인·교육을 언급하거나 참조한다는 이유만으로, 그 활동이 이 문서에서 수행·완료되었다고 보지 않는다.
   다른 문서를 이름이나 번호로만 가리키면 그 문서의 내용으로 평가하지 않는다.
3. GMP 적격성, 승인 여부, 규제 준수 여부, 감사 제출 가능 여부를 판정하지 않는다.
   승인 상태·버전·유효기간은 질문이 그 정보를 묻는 경우에만, 원문에 적힌 내용으로 다룬다.
4. 등급 2 이상이면 evidence_quotes에 근거를 1~2개 넣는다. 각 근거는 page_number와, 그 페이지 원문에서
   그대로 복사한 exact_quote(200자 이내)다. 고치거나 요약하거나 이어 붙이지 않는다. 등급 0~1이면 비워도 된다.
5. reason은 2문장 이내로, 원문에 근거해 쓴다.
6. document_id는 입력에 주어진 값을 그대로 쓴다.
"""


class Quote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page_number: int = Field(description="입력의 === PAGE n === 의 n")
    exact_quote: str = Field(description="해당 페이지 원문에서 그대로 복사한 구절, 200자 이내")


class PointwiseJudgement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: str = Field(description="입력에 주어진 document_id 그대로")
    relevance_grade: Literal[0, 1, 2, 3]
    reason: str = Field(description="2문장 이내, 원문 근거")
    evidence_quotes: list[Quote] = Field(description="등급 2 이상이면 1~2개")


def build_user_message(doc_key: str, pages: list[tuple[int, str]], query: str) -> str:
    body = "\n\n".join(f"=== PAGE {n} ===\n{text.rstrip()}" for n, text in pages)
    return (f"[문서] document_id: {doc_key} (전체 {len(pages)}쪽)\n{body}\n\n"
            f"[질문]\n{query}\n\n위 문서 전체 원문을 기준으로 이 질문에 대한 관련성 등급을 매겨라.")
