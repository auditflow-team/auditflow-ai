"""v4 실험 백엔드 — GPT·Qwen을 같은 생성 설정으로 (실험 전용). 담당: 최윤지. SIMULATION / NOT FOR REGULATORY USE.

운영 모듈(``rag_service.local_backend``·``rag_service.openai_backend``)은 바꾸지 않습니다. 차이는 API 형식 어댑터뿐입니다.
- 같은 system/user 문자열, 같은 JSON 스키마(OpenAI ``response_format`` / Ollama ``format``), temperature 0, 출력 상한 1,500.
- Qwen: 운영 ``OllamaBackend``의 연결·로컬 모델 확인을 그대로 쓰고, **요청 옵션만** 실험 값(num_ctx·num_predict)으로 바꿉니다.
- GPT: 운영 ``OpenAIDocumentBackend`` 그대로 (``max_output_tokens``만 실험 값).

토크나이저가 달라 같은 숫자의 토큰 상한이 같은 조건은 아닙니다. 그래서 두 모델 모두 (1) 입력이 잘리지 않을 것
(Qwen: ``prompt_eval_count + num_predict <= num_ctx``, 넘으면 해당 문서를 ``CONTEXT_OVERFLOW``로 표시),
(2) 출력 상한이 실제 최대 출력보다 충분히 클 것(``finish_reason=length`` 건수 보고)을 확인하고 실제 사용량을 기록합니다.
"""

from __future__ import annotations

import os

from rag_service.answer import Completion

GENERATION = {
    "temperature": 0,
    "max_output_tokens": 1500,  # 두 모델 공통 출력 상한 (v3 GPT 실측 최대 436 → v4 스키마 증가분 여유)
    "openai": {"model": "gpt-5.4-mini", "timeout_s": 30.0, "max_retries": 0},
    "ollama": {"model": "qwen3:8b", "num_ctx": 16384, "num_predict": 1500, "think": False, "timeout_s": 600.0,
               "max_parallel": 1},
}


def make_openai_backend(environ=None):
    from rag_service.openai_backend import KEY_ENV, OpenAIDocumentBackend
    env = os.environ if environ is None else environ
    key = (env.get(KEY_ENV) or "").strip()
    if not key:
        return None
    g = GENERATION["openai"]
    return OpenAIDocumentBackend(key, model=g["model"], timeout_s=g["timeout_s"], max_output_tokens=GENERATION["max_output_tokens"])


class ExperimentOllamaBackend:
    """운영 ``OllamaBackend``를 감싸 요청 옵션만 실험 값으로. 연결 조건·로컬 모델 확인은 운영 구현 그대로."""

    runs_locally = True

    def __init__(self, url: str, *, timeout_s: float | None = None):
        from rag_service.local_backend import OllamaBackend
        g = GENERATION["ollama"]
        self._inner = OllamaBackend(url, model=g["model"], timeout_s=timeout_s or g["timeout_s"])
        self.options = {"num_ctx": g["num_ctx"], "num_predict": g["num_predict"], "temperature": GENERATION["temperature"]}
        self.max_output_tokens = g["num_predict"]
        self.num_ctx = g["num_ctx"]

    @property
    def model(self):
        return self._inner.model

    def complete(self, system: str, user: str, schema: dict) -> Completion:
        from rag_service.local_backend import THINK, LocalModelError, LocalModelNotVerified, _int
        inner = self._inner
        model_id = inner.verify_local_model()
        inner.model = model_id
        body = {"model": inner.tag, "stream": False, "think": GENERATION["ollama"]["think"], "options": dict(self.options),
                "format": schema["json_schema"]["schema"],
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        out = inner._request("POST", "/api/chat", body, inner.timeout_s)
        if out.get("model") != inner.tag or out.get("remote_host") or out.get("remote_model"):
            raise LocalModelNotVerified("RESPONSE_MODEL_MISMATCH")
        message = out.get("message") if isinstance(out.get("message"), dict) else {}
        content = message.get("content")
        if not isinstance(content, str):
            raise LocalModelError("INVALID_RESPONSE_SHAPE")
        content = THINK.sub("", content).strip()
        finish = out.get("done_reason") if out.get("done") is True else "incomplete"
        tin, tout = _int(out.get("prompt_eval_count")), _int(out.get("eval_count"))
        if tin is not None and tin + self.options["num_predict"] > self.options["num_ctx"]:
            finish = "context_overflow"  # 입력이 잘렸을 수 있음 → 서비스가 INCOMPLETE_OUTPUT으로 보류, 평가에서 따로 셈
        return Completion(content, finish if isinstance(finish, str) else "incomplete", None, model_id, tin, tout)


__all__ = ["GENERATION", "ExperimentOllamaBackend", "make_openai_backend"]
