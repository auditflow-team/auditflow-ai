"""외부 모델 전송 허용 정책 (질문 라우터 전용). 담당: 최윤지. SIMULATION / NOT FOR REGULATORY USE.

**내부 열람 권한 ≠ 외부 모델 전송 허용.** ACL·Scope·공개 등급(``disclosure_class``)은 "이 사람이 이 문서를 볼 수 있나"를
정합니다. 이 정책은 그와 별개로 "이 질문을 회사 밖 모델 API(Jev 라우터)로 보내도 되나"를 정합니다.

- ``EXTERNAL_LLM_TRANSFER``는 **질문 라우터의 외부 전송에만** 적용됩니다 (contracts §5-J, PROPOSED).
- 기본값은 **전송 금지**(``deny``). 설정이 없거나 모르는 값이면 금지로 봅니다(fail-closed).
- ``synthetic_only``: 운영자가 "이 배포의 질문은 합성 데이터(SIMULATION)"임을 명시한 경우에만 질문 전송을 허용합니다.
- **문서 본문·청크·검색 근거·인용 구절은 이 값과 상관없이 외부로 보내지 않습니다** (합성 문서 포함, contracts §0-3).
  그래서 문서 전송을 허용하는 함수는 두지 않습니다. 근거 답변은 로컬 모델만 씁니다 (``rag_service.answer``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import logging
import os

ENV_NAME = "EXTERNAL_LLM_TRANSFER"
ALLOWED_VALUES = ("deny", "synthetic_only")
# 외부 SDK·HTTP 클라이언트는 DEBUG에서 요청 본문(질문·문서 원문)과 헤더를 남길 수 있습니다. 앱이 DEBUG로 실행돼도
# 이 로거들은 INFO 미만을 버리게 고정합니다 (키·원문 비노출).
QUIET_LOGGERS = ("openai", "httpx", "httpcore", "httpx2", "typesafe_sdk")


def quiet_client_loggers() -> None:
    for name in QUIET_LOGGERS:
        lg = logging.getLogger(name)
        if lg.level == logging.NOTSET or lg.level < logging.INFO:
            lg.setLevel(logging.INFO)


@dataclass(frozen=True)
class ExternalTransferPolicy:
    mode: str = "deny"

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "ExternalTransferPolicy":
        value = ((os.environ if environ is None else environ).get(ENV_NAME) or "").strip().lower()
        return cls(value if value in ALLOWED_VALUES else "deny")

    @property
    def question_allowed(self) -> bool:
        return self.mode == "synthetic_only"
