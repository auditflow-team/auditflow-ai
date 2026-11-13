"""Jev 질문 라우터 (운영 후보 J0-ops). 담당: 최윤지. SIMULATION / NOT FOR REGULATORY USE.

질문이 원하는 **출력 형태만** 분류합니다: DOCUMENT_SEARCH(B0 문서 Top5로 충분) / EVIDENCE_ANSWER(Top5 + 근거 답변).
승인·적격성·공개 가능 여부를 판단하지 않으며, 결과를 검색 순위·Rule Engine·Release Gate·QA 판단에 쓰지 않습니다.

- 프롬프트: R1 실험 J0(Zero-shot) 원문 그대로 (prompt sha256 ``ed78300a…``, 테스트로 고정 설정과 대조).
- 모델: ``jev-1.14.0`` 고정. 응답의 model이 다르면 결과를 쓰지 않고 fallback.
- 재시도 없음(RetryPolicy max_retries=0), 타임아웃 기본 10초.
- 어떤 실패든(키 없음·전송 금지·SDK 없음·타임아웃·연결·API 오류·응답 검증 실패) **DOCUMENT_SEARCH로 fallback**합니다.
  DOCUMENT_SEARCH는 기존 B0 Top5 그대로라 라우터가 없어도 안전한 기본 동작입니다.
- confidence·확률은 로그와 결과 객체에만 남기고 경로 결정에 쓰지 않습니다(임계값 없음).
- API 키·질문 원문은 로그에 남기지 않습니다.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import logging
import os
import time

from rag_service.external_policy import ExternalTransferPolicy, quiet_client_loggers

logger = logging.getLogger(__name__)

DOCUMENT_SEARCH, EVIDENCE_ANSWER = "DOCUMENT_SEARCH", "EVIDENCE_ANSWER"
LABELS = (DOCUMENT_SEARCH, EVIDENCE_ANSWER)
MODEL = "jev-1.14.0"
BASE_URL = "https://api.typesafe.ai"
TIMEOUT_S = 10.0
QUESTION_NAME = "route"
API_KEY_ENV = "TYPESAFE_API_KEY"
PROMPT_VERSION = "r1-j0-zero-shot"
PROMPT_SHA256 = "ed78300abb05072e2c80ba6dc751c1ab6c0e7689c169d1b5048c68c60bf76fd1"
# R1 실험 J0 원문 (ai/rag_routing/experiments/r1_dev38_j0_j1_v1.json experiments.J0 / common.criteria). 수정 금지.
INSTRUCTIONS = "감사 대응 시스템(합성 데이터 시뮬레이션)에 들어온 사용자 질문입니다. 시스템은 모든 질문에 대해 같은 문서 검색을 실행해 관련 문서 상위 5건(문서 제목, 페이지, 짧은 원문 발췌)을 보여 줍니다. 이 질문은 문서 5건만 보여 주면 충분한지, 아니면 문서 본문을 읽고 질문에 대한 답도 함께 제시해야 하는지 고르세요.\n\n판단 방법:\n1. 사용자가 최종적으로 받고 싶은 것이 무엇인지로 판단합니다. 질문의 말투(명령형·의문형), 문서번호가 들어 있는지, 특정 단어가 있는지만으로 판단하지 않습니다.\n2. 사용자가 문서·기록·보고서·자료 그 자체를 열람하거나 확인하려는 것이면 문서 5건으로 충분합니다. 질문 속의 내용 표현(결과, 기준, 날짜 등)이 어떤 문서인지를 설명하는 수식어일 뿐이면 여기에 해당합니다.\n3. '요약', '비교', '목록' 같은 말이 시스템에게 시키는 작업이 아니라 문서의 이름이나 종류를 가리키면 문서 5건으로 충분합니다.\n4. 사용자가 문서 안에 적힌 사실, 수치, 날짜, 기준, 순서, 원인 같은 정보 자체를 알고 싶어 하면 답이 필요합니다. 문서만 보여 주고 답을 주지 않으면 요청이 끝나지 않는 경우입니다.\n5. 문서를 찾아 달라는 요청과 본문 내용에 대한 질문이 함께 있으면 답이 필요한 쪽을 고릅니다."  # noqa: E501
CRITERIA = {
    DOCUMENT_SEARCH: "문서 검색 결과 상위 5건만 보여 주면 사용자 요청이 충족되는 질문. 사용자가 원하는 것이 문서·기록·보고서·자료 그 자체(열람·확인할 대상)인 경우.",  # noqa: E501
    EVIDENCE_ANSWER: "문서 상위 5건 외에, 문서 본문에 적힌 사실·수치·날짜·기준·순서·원인 등에 대한 답을 함께 제시해야 요청이 충족되는 질문.",  # noqa: E501
}


@dataclass(frozen=True)
class RouteDecision:
    route: str
    source: str  # "jev" | "fallback" | "disabled"
    reason: str | None = None  # fallback/disabled 사유 코드 (예: TIMEOUT, TRANSFER_NOT_ALLOWED)
    confidence: float | None = None
    probabilities: dict | None = None
    model: str | None = None
    latency_ms: float | None = None
    input_tokens: int | None = None


def _fallback(source: str, reason: str, t0: float | None = None, **kw) -> RouteDecision:
    ms = round((time.perf_counter() - t0) * 1000, 1) if t0 is not None else None
    logger.warning("router %s -> DOCUMENT_SEARCH (%s)", source, reason)
    return RouteDecision(DOCUMENT_SEARCH, source, reason, latency_ms=ms, **kw)


class JevRouter:
    """``route(query) -> RouteDecision``. 예외를 밖으로 던지지 않습니다(항상 DOCUMENT_SEARCH 또는 Jev 결과)."""

    def __init__(self, api_key: str | None, policy: ExternalTransferPolicy, *, model: str = MODEL,
                 timeout_s: float = TIMEOUT_S, base_url: str = BASE_URL, transport=None):
        self._api_key = (api_key or "").strip() or None
        self.policy, self.model, self.timeout_s, self.base_url = policy, model, timeout_s, base_url
        self._transport = transport  # tests only (httpx2.MockTransport)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None, **kw) -> "JevRouter":
        env = os.environ if environ is None else environ
        return cls(env.get(API_KEY_ENV), ExternalTransferPolicy.from_env(env), **kw)

    @property
    def enabled(self) -> bool:
        return self._api_key is not None and self.policy.question_allowed

    def route(self, query: str) -> RouteDecision:
        if not self.policy.question_allowed:
            return _fallback("disabled", "TRANSFER_NOT_ALLOWED")
        if self._api_key is None:
            return _fallback("disabled", "NOT_CONFIGURED")
        try:
            from typesafe_sdk import Choice, RetryPolicy, TypeSafeClient, TypeSafeError
            from typesafe_sdk import (TypeSafeAPIConnectionError, TypeSafeAPIResponseValidationError,
                                      TypeSafeAPITimeoutError)
        except ImportError:
            return _fallback("disabled", "SDK_NOT_INSTALLED")
        quiet_client_loggers()
        retry = RetryPolicy(max_retries=0, api_connection_error=False, api_timeout_error=False)
        questions = {QUESTION_NAME: Choice(instructions=INSTRUCTIONS, criteria=dict(CRITERIA))}
        t0 = time.perf_counter()
        try:
            with TypeSafeClient(api_key=self._api_key, model=self.model, base_url=self.base_url,
                                timeout=self.timeout_s, retry=retry, transport=self._transport) as client:
                resp = client.system_one(query, questions)
        except TypeSafeAPITimeoutError:
            return _fallback("fallback", "TIMEOUT", t0)
        except TypeSafeAPIConnectionError:
            return _fallback("fallback", "CONNECTION_ERROR", t0)
        except TypeSafeAPIResponseValidationError:
            return _fallback("fallback", "PARSE_ERROR", t0)
        except TypeSafeError as exc:
            return _fallback("fallback", f"API_ERROR:{getattr(exc, 'status', None) or type(exc).__name__}", t0)
        except Exception as exc:  # unexpected SDK failure: never break search
            return _fallback("fallback", f"UNEXPECTED:{type(exc).__name__}", t0)
        ms = round((time.perf_counter() - t0) * 1000, 1)
        ans = resp.answers.get(QUESTION_NAME) if resp.answers else None
        if ans is None or getattr(ans, "type", None) != "choice" or ans.choice not in LABELS:
            return _fallback("fallback", "PARSE_ERROR", t0, model=resp.model)
        if resp.model != self.model:
            return _fallback("fallback", "MODEL_MISMATCH", t0, model=resp.model)
        tokens = getattr(resp.usage, "input_tokens", None) if resp.usage else None
        logger.info("router jev route=%s confidence=%s model=%s latency_ms=%s", ans.choice, ans.confidence,
                    resp.model, ms)
        return RouteDecision(ans.choice, "jev", None, ans.confidence, dict(ans.probabilities or {}), resp.model, ms,
                             tokens)
