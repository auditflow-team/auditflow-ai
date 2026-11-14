"""OpenAI Structured Outputs 연결 (Action Item 추출·request_text 분리 전용, 기본 GPT-5.4-mini — ADR-016 검토 중).

- 환경변수: OPENAI_API_KEY (필수), LLM_MODEL (선택, 기본 gpt-5.4-mini. 이전 기본값 gpt-4o-mini는 LLM_MODEL로 계속 고를 수 있음)
  — 루트 .env.example에 이미 있음
- 보내는 내용: 시스템 프롬프트 + 감사관 요청문(raw_text)뿐입니다. request_text v3(app.action_items.request_text_v3)는 여기에
  그 요청문에서 추출한 Action Item의 제목·증빙 유형 코드·범위 값을 더해 보냅니다. 사내 문서 본문·검색 결과·문서 제목은 보내지 않습니다
  (contracts §0-3: 외부로는 감사 요청문·검색 질문만. 문서 본문을 다루는 근거 답변은 로컬 모델 전용이며 이 모듈과 무관).
- `openai` 패키지는 이 클래스를 만들 때만 import합니다. 테스트는 가짜 LLM을 쓰므로 패키지가 없어도 됩니다.
- CI에서는 실제 API를 호출하지 않습니다 (docs/ci-design.md).
"""

from __future__ import annotations

import os
from typing import TypeVar

from pydantic import BaseModel

from app.action_items.extraction import ExtractionError

T = TypeVar("T", bound=BaseModel)

# STEP 10·11 평가(2026-11-13)에서 요청한 ID 그대로. 응답 모델은 gpt-5.4-mini-2026-03-17이었음
DEFAULT_MODEL = "gpt-5.4-mini"


class OpenAIStructuredLLM:
    def __init__(self, model: str | None = None, api_key: str | None = None):
        from openai import OpenAI  # 지연 import

        key = api_key or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise ExtractionError("OPENAI_API_KEY가 설정되지 않았습니다")
        self._client = OpenAI(api_key=key)
        self.model = model or os.environ.get("LLM_MODEL") or DEFAULT_MODEL

    def parse(self, system: str, user: str, schema: type[T]) -> T:
        completions = self._client.beta.chat.completions
        try:
            res = completions.parse(
                model=self.model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                response_format=schema,
                temperature=0,
            )
        except Exception as e:
            raise ExtractionError(failure_reason(e, self.model)) from e
        msg = res.choices[0].message
        if getattr(msg, "refusal", None):
            raise ExtractionError(f"LLM이 응답을 거부했습니다: {msg.refusal}")
        if msg.parsed is None:
            raise ExtractionError("LLM 응답을 스키마로 읽지 못했습니다")
        return msg.parsed


def failure_reason(e: Exception, model: str) -> str:
    """OpenAI 오류 → 화면에 보일 원인 (키 값·응답 원문은 넣지 않음 — 401 메시지에는 키 일부가 들어 있음)."""
    import openai

    if isinstance(e, openai.AuthenticationError):
        return "OpenAI 키가 올바르지 않습니다 (401) — infra/.env의 OPENAI_API_KEY를 확인하세요"
    if isinstance(e, openai.RateLimitError):
        if getattr(e, "code", None) == "insufficient_quota":
            return "OpenAI 계정 크레딧(잔액)이 없습니다 (429 insufficient_quota)"
        return "OpenAI 요청 한도를 넘었습니다 (429) — 잠시 뒤 다시 등록하세요"
    if isinstance(e, (openai.PermissionDeniedError, openai.NotFoundError)):
        return f"이 키로 모델 {model}을(를) 쓸 수 없습니다 ({e.status_code}) — 프로젝트 모델 권한 또는 LLM_MODEL을 확인하세요"
    if isinstance(e, openai.APIConnectionError):
        return "OpenAI 서버에 연결하지 못했습니다 — 네트워크·방화벽·프록시를 확인하세요"
    if isinstance(e, openai.APIStatusError):
        return f"OpenAI가 요청을 거부했습니다 ({e.status_code}, {getattr(e, 'code', None) or type(e).__name__})"
    return f"Action Item 추출 실패: {type(e).__name__}"
