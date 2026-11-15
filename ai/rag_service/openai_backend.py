"""GPT-5.4-mini 문서 근거 요약 백엔드 (Document Focus 전용). 담당: 최윤지. SIMULATION / NOT FOR REGULATORY USE.

**PROPOSED — 백업 브랜치 전용. 외부 API이므로 ``runs_locally = False``**입니다. ``DocumentFocusService``는 별도 승인
스위치(``EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER=approved``)가 없으면 이 백엔드를 **호출하지 않습니다** (contracts §0-3:
문서 본문·청크·제목·인용 구절은 실제·합성 모두 외부 전송 금지). 근거 답변(``LocalAnswerGenerator``)은 이 백엔드를 받지 않습니다.

- ``complete(system, user, schema) -> Completion``: ``OllamaBackend``와 같은 계약 (같은 프롬프트·스키마·검증을 씀).
- 인증은 Action Item 추출과 같은 ``OPENAI_API_KEY``를 읽습니다 (추출 코드는 바꾸지 않음). 모델은 ``EVIDENCE_FOCUS_OPENAI_MODEL``
  (기본 ``gpt-5.4-mini``). 재시도 0회, 타임아웃·출력 토큰 상한 고정. 키·본문·응답 원문은 로그에 남기지 않습니다.
- ``openai`` 패키지는 객체를 만들 때만 import합니다 (테스트는 가짜 클라이언트를 주입).
"""

from __future__ import annotations

import os

from rag_service.answer import Completion

DEFAULT_MODEL = "gpt-5.4-mini"
MODEL_ENV = "EVIDENCE_FOCUS_OPENAI_MODEL"
KEY_ENV = "OPENAI_API_KEY"
TIMEOUT_ENV = "EVIDENCE_FOCUS_TIMEOUT_S"
MAX_OUTPUT_ENV = "EVIDENCE_FOCUS_MAX_OUTPUT_TOKENS"
DEFAULT_TIMEOUT_S = 30.0
DEFAULT_MAX_OUTPUT_TOKENS = 1000  # v3: 요구사항·근거 줄·요약 문장(근거 연결) JSON. 넘으면 finish_reason=length → UNVERIFIED (v2.1.1은 400)


class OpenAIDocumentBackend:
    runs_locally = False  # 외부 API: DocumentFocusService의 전송 승인 없이는 호출되지 않음

    def __init__(self, api_key: str, *, model: str = DEFAULT_MODEL, timeout_s: float = DEFAULT_TIMEOUT_S,
                 max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS, client=None):
        if not api_key and client is None:
            raise ValueError("OPENAI_API_KEY is not set")
        if not 0 < timeout_s <= 120 or not 32 <= max_output_tokens <= 2000:
            raise ValueError("timeout_s must be in (0, 120] and max_output_tokens in [32, 2000]")
        self.model, self.timeout_s, self.max_output_tokens = model, timeout_s, max_output_tokens
        if client is None:
            from openai import OpenAI  # lazy import
            client = OpenAI(api_key=api_key, timeout=timeout_s, max_retries=0)  # 무제한 재시도 금지: 0회
        self._client = client

    def complete(self, system: str, user: str, schema: dict) -> Completion:
        res = self._client.chat.completions.create(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format=schema,
            temperature=0,
            max_completion_tokens=self.max_output_tokens,
        )
        choice = res.choices[0]
        msg = choice.message
        usage = getattr(res, "usage", None)
        return Completion(content=getattr(msg, "content", None), finish_reason=choice.finish_reason or "incomplete",
                          refusal=getattr(msg, "refusal", None), model=getattr(res, "model", None) or self.model,
                          input_tokens=getattr(usage, "prompt_tokens", None), output_tokens=getattr(usage, "completion_tokens", None))


def openai_backend_from_env(environ=None) -> OpenAIDocumentBackend | None:
    env = os.environ if environ is None else environ
    key = (env.get(KEY_ENV) or "").strip()
    if not key:
        return None
    return OpenAIDocumentBackend(
        key, model=(env.get(MODEL_ENV) or "").strip() or DEFAULT_MODEL,
        timeout_s=float((env.get(TIMEOUT_ENV) or "").strip() or DEFAULT_TIMEOUT_S),
        max_output_tokens=int((env.get(MAX_OUTPUT_ENV) or "").strip() or DEFAULT_MAX_OUTPUT_TOKENS))
