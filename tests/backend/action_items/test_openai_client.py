"""Action Item 추출 LLM 연결 — 기본 모델·환경변수·전송 내용 (실제 API 호출 없음, docs/ci-design.md).

OpenAI 클라이언트 객체는 만들지만 네트워크 요청은 보내지 않습니다. 키는 가짜 값입니다.
"""

import pytest

from app.action_items import openai_client
from app.action_items.extraction import ExtractionError, LlmActionItem, LlmExtraction, extract_action_items

FAKE_KEY = "test-not-a-real-key"


def test_default_model_is_gpt_5_4_mini(monkeypatch):
    """ADR-016 (STEP 11): LLM_MODEL이 비어 있으면 gpt-5.4-mini."""
    pytest.importorskip("openai")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    assert openai_client.DEFAULT_MODEL == "gpt-5.4-mini"
    assert openai_client.OpenAIStructuredLLM(api_key=FAKE_KEY).model == "gpt-5.4-mini"
    monkeypatch.setenv("LLM_MODEL", "")  # .env.example처럼 빈 값이어도 기본값
    assert openai_client.OpenAIStructuredLLM(api_key=FAKE_KEY).model == "gpt-5.4-mini"


def test_llm_model_env_and_argument_still_override(monkeypatch):
    """이전 기본값(gpt-4o-mini)으로 되돌리기: LLM_MODEL 또는 생성자 인자."""
    pytest.importorskip("openai")
    monkeypatch.setenv("LLM_MODEL", "gpt-4o-mini")
    assert openai_client.OpenAIStructuredLLM(api_key=FAKE_KEY).model == "gpt-4o-mini"
    assert openai_client.OpenAIStructuredLLM(model="gpt-x", api_key=FAKE_KEY).model == "gpt-x"


def test_missing_key_still_fails_closed(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    pytest.importorskip("openai")
    with pytest.raises(ExtractionError):
        openai_client.OpenAIStructuredLLM()


class _Recorder:
    model = "recorder"

    def __init__(self):
        self.calls = []

    def parse(self, system, user, schema):
        self.calls.append((system, user, schema))
        return LlmExtraction(items=[LlmActionItem(title="t", description=user, evidence_type_codes=["SOP"],
                                                  product_code=None, lot_code=None, change_number=None)])


def test_extraction_sends_only_the_prompt_and_the_request_text():
    """LLM에는 시스템 프롬프트와 감사관 요청문만 갑니다 (문서 본문·검색 결과 없음)."""
    llm = _Recorder()
    extract_action_items("  CHG-2507 변경 승인 기록 보여줘.  ", llm)
    [(system, user, schema)] = llm.calls
    assert user == "CHG-2507 변경 승인 기록 보여줘." and schema is LlmExtraction
    assert "DOC-" not in system and "snippet" not in system.lower()


def test_openai_errors_become_plain_reasons_without_key_text():
    """실패 원인을 화면에 보여 줌. 401 응답 원문(키 일부 포함)은 넣지 않음."""
    openai = pytest.importorskip("openai")
    import httpx

    def err(cls, status, code=None):
        resp = httpx.Response(status, request=httpx.Request("POST", "https://api.openai.com/v1/chat/completions"))
        return cls("Incorrect API key provided: sk-proj-****abcd", response=resp, body={"code": code} if code else None)

    r = openai_client.failure_reason
    assert "401" in r(err(openai.AuthenticationError, 401), "m") and "sk-" not in r(err(openai.AuthenticationError, 401), "m")
    assert "insufficient_quota" in r(err(openai.RateLimitError, 429, "insufficient_quota"), "m")
    assert "gpt-5.4-mini" in r(err(openai.NotFoundError, 404, "model_not_found"), "gpt-5.4-mini")
    assert "연결" in r(openai.APIConnectionError(request=httpx.Request("POST", "https://x")), "m")
