"""OpenAI Structured Outputs 연결 (GPT-4o-mini).

- 환경변수: OPENAI_API_KEY (필수), LLM_MODEL (선택, 기본 gpt-4o-mini) — 루트 .env.example에 이미 있음
- `openai` 패키지는 이 클래스를 만들 때만 import합니다. 테스트는 가짜 LLM을 쓰므로 패키지가 없어도 됩니다.
- CI에서는 실제 API를 호출하지 않습니다 (docs/ci-design.md).
"""

from __future__ import annotations

import os
from typing import TypeVar

from pydantic import BaseModel

from app.action_items.extraction import ExtractionError

T = TypeVar("T", bound=BaseModel)

DEFAULT_MODEL = "gpt-4o-mini"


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
        res = completions.parse(
            model=self.model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format=schema,
            temperature=0,
        )
        msg = res.choices[0].message
        if getattr(msg, "refusal", None):
            raise ExtractionError(f"LLM이 응답을 거부했습니다: {msg.refusal}")
        if msg.parsed is None:
            raise ExtractionError("LLM 응답을 스키마로 읽지 못했습니다")
        return msg.parsed
