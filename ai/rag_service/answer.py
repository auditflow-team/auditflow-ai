"""근거 기반 답변 생성 + 서버 검증 (EVIDENCE_ANSWER). 담당: 최윤지. SIMULATION / NOT FOR REGULATORY USE.

모델은 ``evidence.extract_evidence``가 준 근거 원문만 보고, 주장(claim)마다 근거 ID와 **원문에서 그대로 복사한 구절**을
붙여 JSON으로 답합니다. 서버는 모델 출력을 믿지 않고 다음을 결정적으로 다시 검사합니다. 하나라도 실패하면 답 전체를
버리고 ``NO_EVIDENCE``로 돌려줍니다(일부만 보여 주지 않음).

1. 근거 ID가 이번 요청의 근거 목록에 있음
2. 인용 구절이 그 근거 청크 원문과 해당 페이지 원문에 그대로 있음 (공백만 정규화) → 인용 페이지 확정
3. 주장 속 숫자·날짜·코드가 모두 인용 구절 안에 있음 (의미 일치의 결정적 하한 검사)
4. 승인·적격·제출/공개 가능 여부 같은 판단 표현이 없음 (contracts §0-6)
5. 부정 극성 일치: 인용과 주장 중 한쪽에만 부정 표현(않·없·아니·못·금지·불가)이 있으면 거부
6. 내용 겹침: 주장 글자 bigram의 40% 이상이 인용 구절에 있어야 함 (인용과 무관한 주장 차단)

5·6은 결정적 휴리스틱이며 의미 판정기가 아닙니다. 반의어 치환(예: 감소 → 증가)처럼 단어 일부만 바꾼 반대 주장은
통과할 수 있습니다. 이 범위 밖의 의미 오류는 모델 지시(규칙 1·4)와 사용자의 원문 확인에 의존합니다.

- 근거가 없거나 모델이 답할 수 없다고 하면 ``NO_EVIDENCE``. 외부 전송 금지·키 없음·모델 오류는 ``UNAVAILABLE``.
- 모델: 기본 ``gpt-4o-mini-2024-07-18`` (스냅샷 고정, ``EVIDENCE_ANSWER_MODEL``로 변경). temperature 0, 재시도 없음.
  주의: 이 스냅샷은 OpenAI 공지상 2027-01-14 제거 예정.
- 키·질문 원문·근거 원문은 로그에 남기지 않습니다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
import json
import logging
import os
import re
import time

from rag_service.evidence import Evidence, normalize
from rag_service.external_policy import ExternalTransferPolicy, quiet_client_loggers

logger = logging.getLogger(__name__)

ANSWERED, NO_EVIDENCE, UNAVAILABLE, NOT_REQUESTED = "ANSWERED", "NO_EVIDENCE", "UNAVAILABLE", "NOT_REQUESTED"
DEFAULT_MODEL = "gpt-4o-mini-2024-07-18"
MODEL_ENV, API_KEY_ENV, FALLBACK_KEY_ENV = "EVIDENCE_ANSWER_MODEL", "EVIDENCE_ANSWER_OPENAI_API_KEY", "OPENAI_API_KEY"
TIMEOUT_S, MAX_TOKENS, MAX_CLAIMS, MAX_STATEMENT, MIN_QUOTE = 20.0, 700, 6, 400, 4
PROMPT_VERSION = "evidence-answer-v1"
# OpenAI Standard 공식 단가 (https://developers.openai.com/api/docs/pricing, 2026-11-11 확인). 다른 모델이면 비용 None.
PRICES = {"gpt-4o-mini-2024-07-18": (0.15, 0.60), "gpt-4o-mini": (0.15, 0.60)}

SYSTEM_PROMPT = """당신은 제약회사 내부 직원용 감사 대응 시스템(합성 데이터 시뮬레이션)의 근거 기반 답변 도우미입니다.
사용자 메시지의 [근거] 블록에 있는 원문만 사용해 질문에 답합니다.

규칙:
1. 근거에 적힌 사실만 씁니다. 근거에 없는 사실·수치·날짜·이름·코드를 만들거나 추측하지 않습니다.
2. 답변을 주장(claim) 단위로 나누고, 주장마다 근거 ID와 그 근거 원문에서 한 글자도 바꾸지 않고 복사한 연속 구절(quote)을 붙입니다.
3. 주장에 쓴 숫자·날짜·코드는 반드시 그 주장의 quote 안에 그대로 있어야 합니다.
4. 근거로 질문에 답할 수 없으면 answer_status를 NO_EVIDENCE로 하고 claims를 빈 배열로 둡니다. 규칙·원칙·양식 설명 문장을 질문이 묻는 기록 값처럼 쓰지 않습니다.
5. 문서의 적격성, 승인 여부, 제출·공개·사용 가능 여부, 규제 적합성을 판단하거나 권고하지 않습니다. 문서에 적힌 상태·결과는 "문서에 그렇게 기록되어 있다"는 사실로만 씁니다.
6. 질문에 대한 답 외의 내용을 쓰지 않습니다."""

# 결정적 휴리스틱 (의미 판정기가 아님). 숫자 없는 주장의 일부 오류만 잡습니다 — 반의어 치환 등은 못 잡음(보고서 참고).
NEGATION = re.compile(r"않|없|아니|아닌|못|금지|불가")
MIN_OVERLAP = 0.4  # 주장 글자 bigram 중 인용 구절에 있는 비율의 하한
NUMBER_OR_CODE = re.compile(r"[A-Za-z]+(?:-[A-Za-z0-9]+)+|\d+(?:[.,:/\-–~]\d+)*")
JUDGMENT = re.compile(
    r"(제출|공개|사용|투입|출하|배포)\s*(해도|하셔도|할\s*수\s*있|이\s*가능|가능합)"
    r"|적격(합니다|하다|함|으로\s*판단|입니다)|부적격(합니다|입니다|으로\s*판단)"
    r"|승인(해도|하셔도|할\s*수\s*있|이\s*가능|해야)|문제(가)?\s*없(습니다|다|음)"
    r"|권고합니다|권장합니다|추천합니다|적합하다고\s*판단|규제\s*요건을\s*충족")


@dataclass(frozen=True)
class Citation:
    citation_id: str
    evidence_id: str
    document: object  # DocRef
    title: str
    page: int
    section_path: str | None
    quote: str


@dataclass(frozen=True)
class Claim:
    statement: str
    citation_id: str


@dataclass(frozen=True)
class GroundedAnswer:
    status: str
    reason: str | None = None
    claims: tuple[Claim, ...] = ()
    citations: tuple[Citation, ...] = ()
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    latency_ms: float | None = None
    meta: dict = field(default_factory=dict)

    @property
    def text(self) -> str | None:
        return "\n".join(c.statement for c in self.claims) if self.status == ANSWERED else None


def response_schema(evidence_ids) -> dict:
    return {"type": "json_schema", "json_schema": {"name": "grounded_answer", "strict": True, "schema": {
        "type": "object", "additionalProperties": False, "required": ["answer_status", "claims"],
        "properties": {
            "answer_status": {"type": "string", "enum": [ANSWERED, NO_EVIDENCE]},
            "claims": {"type": "array", "items": {
                "type": "object", "additionalProperties": False, "required": ["statement", "evidence_id", "quote"],
                "properties": {"statement": {"type": "string"},
                               "evidence_id": {"type": "string", "enum": list(evidence_ids)},
                               "quote": {"type": "string"}}}}}}}}


def user_message(query: str, evidence: list[Evidence]) -> str:
    blocks = [f"질문: {query}", "", "[근거]"]
    for ev in evidence:
        pages = f"{ev.page_start}" if ev.page_start == ev.page_end else f"{ev.page_start}-{ev.page_end}"
        blocks.append(f"[{ev.evidence_id}] 문서: {ev.title} | 페이지: {pages} | 소제목: {ev.section_path or '(없음)'}")
        blocks.append(ev.text)
        blocks.append("")
    return "\n".join(blocks)


def _bigrams(text: str) -> set[str]:
    s = re.sub(r"[\W_]+", "", text)
    return {s[i:i + 2] for i in range(len(s) - 1)}


def content_overlap(statement: str, quote: str) -> float:
    """주장의 글자 bigram 중 인용 구절에도 있는 비율 (공백·문장부호 제외). 0~1."""
    s = _bigrams(statement)
    return len(s & _bigrams(quote)) / len(s) if s else 0.0


def validate(raw: dict, evidence: list[Evidence]) -> GroundedAnswer:
    """모델 JSON → 검증된 답. 실패하면 NO_EVIDENCE + 사유 코드 (all-or-nothing)."""
    if not isinstance(raw, dict) or raw.get("answer_status") not in (ANSWERED, NO_EVIDENCE) \
            or not isinstance(raw.get("claims"), list):
        return GroundedAnswer(NO_EVIDENCE, "INVALID_OUTPUT")
    if raw["answer_status"] == NO_EVIDENCE:
        return GroundedAnswer(NO_EVIDENCE, "MODEL_NO_EVIDENCE")
    claims_in = raw["claims"]
    if not claims_in:
        return GroundedAnswer(NO_EVIDENCE, "EMPTY_ANSWER")
    if len(claims_in) > MAX_CLAIMS:
        return GroundedAnswer(NO_EVIDENCE, "TOO_MANY_CLAIMS")
    by_id = {ev.evidence_id: ev for ev in evidence}
    claims, citations, cite_ids = [], [], {}
    for c in claims_in:
        if not isinstance(c, dict):
            return GroundedAnswer(NO_EVIDENCE, "INVALID_OUTPUT")
        statement, quote, eid = (c.get("statement") or "").strip(), c.get("quote") or "", c.get("evidence_id")
        ev = by_id.get(eid)
        if ev is None:
            return GroundedAnswer(NO_EVIDENCE, "UNKNOWN_EVIDENCE_ID")
        if not statement or len(statement) > MAX_STATEMENT:
            return GroundedAnswer(NO_EVIDENCE, "INVALID_STATEMENT")
        if len(re.sub(r"\s+", "", quote)) < MIN_QUOTE:
            return GroundedAnswer(NO_EVIDENCE, "QUOTE_TOO_SHORT")
        page = ev.page_of(quote)
        if page is None:
            return GroundedAnswer(NO_EVIDENCE, "QUOTE_NOT_IN_SOURCE")
        nq = normalize(quote)
        missing = [t for t in NUMBER_OR_CODE.findall(statement) if t not in nq]
        if missing:
            return GroundedAnswer(NO_EVIDENCE, "UNSUPPORTED_FACT")
        if JUDGMENT.search(statement):
            return GroundedAnswer(NO_EVIDENCE, "JUDGMENT_EXPRESSION")
        if bool(NEGATION.search(statement)) != bool(NEGATION.search(nq)):
            return GroundedAnswer(NO_EVIDENCE, "POLARITY_MISMATCH")
        if content_overlap(statement, nq) < MIN_OVERLAP:
            return GroundedAnswer(NO_EVIDENCE, "LOW_OVERLAP")
        key = (eid, nq)
        if key not in cite_ids:
            cite_ids[key] = f"C{len(cite_ids) + 1}"
            citations.append(Citation(cite_ids[key], eid, ev.document, ev.title, page, ev.section_path, nq))
        claims.append(Claim(statement, cite_ids[key]))
    return GroundedAnswer(ANSWERED, None, tuple(claims), tuple(citations))


class AnswerGenerator:
    def __init__(self, api_key: str | None, policy: ExternalTransferPolicy, *, model: str = DEFAULT_MODEL,
                 timeout_s: float = TIMEOUT_S, http_client=None):
        self._api_key = (api_key or "").strip() or None
        self.policy, self.model, self.timeout_s = policy, model, timeout_s
        self._http_client = http_client  # tests only (httpx.MockTransport)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None, **kw) -> "AnswerGenerator":
        env = os.environ if environ is None else environ
        model = (env.get(MODEL_ENV) or "").strip() or DEFAULT_MODEL
        key = (env.get(API_KEY_ENV) or "").strip() or env.get(FALLBACK_KEY_ENV)  # dedicated name first (compose)
        return cls(key, ExternalTransferPolicy.from_env(env), model=model, **kw)

    def generate(self, query: str, evidence: list[Evidence]) -> GroundedAnswer:
        if not evidence:
            return GroundedAnswer(NO_EVIDENCE, "NO_CANDIDATE_EVIDENCE")
        if not all(self.policy.document_allowed(ev.document.document_id) for ev in evidence):
            return GroundedAnswer(UNAVAILABLE, "TRANSFER_NOT_ALLOWED")
        if self._api_key is None:
            return GroundedAnswer(UNAVAILABLE, "NOT_CONFIGURED")
        try:
            import openai
        except ImportError:
            return GroundedAnswer(UNAVAILABLE, "SDK_NOT_INSTALLED")
        quiet_client_loggers()
        t0 = time.perf_counter()
        try:
            with openai.OpenAI(api_key=self._api_key, max_retries=0, timeout=self.timeout_s,
                               http_client=self._http_client) as client:
                resp = client.chat.completions.create(
                    model=self.model, temperature=0, max_tokens=MAX_TOKENS,
                    response_format=response_schema([ev.evidence_id for ev in evidence]),
                    messages=[{"role": "system", "content": SYSTEM_PROMPT},
                              {"role": "user", "content": user_message(query, evidence)}])
        except openai.OpenAIError as exc:
            logger.warning("evidence answer LLM error: %s", type(exc).__name__)
            return GroundedAnswer(UNAVAILABLE, f"LLM_ERROR:{type(exc).__name__}",
                                  latency_ms=round((time.perf_counter() - t0) * 1000, 1))
        ms = round((time.perf_counter() - t0) * 1000, 1)
        usage = resp.usage
        tin, tout = (usage.prompt_tokens, usage.completion_tokens) if usage else (None, None)
        price = PRICES.get(resp.model) or PRICES.get(self.model)
        cost = round(tin * price[0] / 1e6 + tout * price[1] / 1e6, 8) if price and tin is not None else None
        common = {"model": resp.model, "input_tokens": tin, "output_tokens": tout, "cost_usd": cost, "latency_ms": ms}
        choice = resp.choices[0] if resp.choices else None
        if choice is None or getattr(choice.message, "refusal", None):
            return GroundedAnswer(NO_EVIDENCE, "MODEL_REFUSAL", **common)
        if choice.finish_reason != "stop":
            return GroundedAnswer(NO_EVIDENCE, f"INCOMPLETE:{choice.finish_reason}", **common)
        try:
            raw = json.loads(choice.message.content or "")
        except ValueError:
            return GroundedAnswer(NO_EVIDENCE, "INVALID_OUTPUT", **common)
        checked = validate(raw, evidence)
        logger.info("evidence answer status=%s reason=%s model=%s latency_ms=%s claims=%d", checked.status,
                    checked.reason, resp.model, ms, len(checked.claims))
        return GroundedAnswer(checked.status, checked.reason, checked.claims, checked.citations, **common)
