"""외부 모델 전송 허용 정책 (Jev 라우팅·근거 답변). 담당: 최윤지. SIMULATION / NOT FOR REGULATORY USE.

**내부 열람 권한 ≠ 외부 모델 전송 허용.** ACL·Scope·공개 등급(``disclosure_class``)은 "이 사람이 이 문서를 볼 수 있나"를
정합니다. 이 정책은 그와 별개로 "이 내용을 회사 밖 모델 API로 보내도 되나"를 정합니다. 둘 다 통과해야 외부 호출을 합니다.

- 기본값은 **전송 금지**(``deny``). 설정이 없거나 모르는 값이면 금지로 봅니다(fail-closed).
- ``synthetic_only``: 운영자가 "이 배포의 코퍼스와 질문은 합성 데이터(SIMULATION)"임을 명시한 경우에만 허용합니다.
  실제 감사 문서·개인정보가 들어가는 배포에서는 이 값을 쓰지 않습니다 (CLAUDE.md §8, contracts §0-1).
- 전송 대상은 두 가지로 나눕니다: 질문 원문(라우터) / 문서 발췌(답변 생성). 문서 발췌는 문서마다 다시 확인합니다
  (``document_allowed``). 지금 구현은 ``synthetic_only``이면 모든 문서를 허용하며, 문서별 예외 규칙은 TBD입니다.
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

    def document_allowed(self, document_id) -> bool:  # noqa: ARG002 — per-document rule TBD
        return self.mode == "synthetic_only"
