"""운영 Jev 라우터(rag_service.router) 오프라인 테스트: httpx2.MockTransport만 사용, 실제 네트워크·API 키 없음.

필요 의존성: typesafe-sdk (ai/requirements-routing.txt). 없으면 import 오류로 실패합니다(skip하지 않음).
"""

import json
import logging

import httpx2
import pytest

from rag_service import router as RT
from rag_service.external_policy import ExternalTransferPolicy

KEY = "jev-test-key-not-real"
ALLOW = ExternalTransferPolicy("synthetic_only")


def jev(label="EVIDENCE_ANSWER", model="jev-1.14.0"):
    return {"model": model, "usage": {"input_tokens": 880, "output_tokens": 40},
            "answers": {"route": {"type": "choice", "choice": label, "confidence": 0.93,
                                  "probabilities": {label: 0.93}}}}


def make(handler, policy=ALLOW, key=KEY, calls=None):
    def h(request):
        if calls is not None:
            calls.append(json.loads(request.content))
        return handler(request)
    return RT.JevRouter(key, policy, transport=httpx2.MockTransport(h))


def test_prompt_is_the_frozen_j0_text():
    from rag_routing.experiments import load_config, prompt_sha256
    cfg = load_config()
    assert RT.INSTRUCTIONS == cfg["experiments"]["J0"]["instructions"]
    assert RT.CRITERIA == cfg["common"]["criteria"]
    assert prompt_sha256(RT.INSTRUCTIONS, RT.CRITERIA) == RT.PROMPT_SHA256 == cfg["experiments"]["J0"]["prompt_sha256"]


def test_success_pins_model_and_sends_only_question_and_prompt():
    calls = []
    d = make(lambda r: httpx2.Response(200, json=jev()), calls=calls).route("변경 승인일 알려줘")
    assert (d.route, d.source, d.reason, d.model, d.confidence) == ("EVIDENCE_ANSWER", "jev", None, "jev-1.14.0", 0.93)
    assert len(calls) == 1 and calls[0]["model"] == "jev-1.14.0" and calls[0]["state"] == "변경 승인일 알려줘"
    assert set(calls[0]["questions"]["route"]["criteria"]) == set(RT.LABELS)


@pytest.mark.parametrize("handler, reason", [
    (lambda r: (_ for _ in ()).throw(httpx2.ReadTimeout("slow")), "TIMEOUT"),
    (lambda r: (_ for _ in ()).throw(httpx2.ConnectError("down")), "CONNECTION_ERROR"),
    (lambda r: httpx2.Response(500, json={"error": "boom"}), "API_ERROR:500"),
    (lambda r: httpx2.Response(429, json={"error": "rate"}), "API_ERROR:429"),
    (lambda r: httpx2.Response(200, json={"model": "jev-1.14.0", "answers": {}}), "PARSE_ERROR"),  # no usage
    (lambda r: httpx2.Response(200, json={"model": "jev-1.14.0", "usage": {}, "answers": {}}), "PARSE_ERROR"),
    (lambda r: httpx2.Response(200, json=jev("MAYBE")), "PARSE_ERROR"),
    (lambda r: httpx2.Response(200, json=jev(model="jev-1.15.0")), "MODEL_MISMATCH"),
])
def test_every_failure_falls_back_to_document_search_once(handler, reason):
    calls = []
    d = make(handler, calls=calls).route("질문")
    assert d.route == "DOCUMENT_SEARCH" and d.source == "fallback" and d.reason.startswith(reason)
    assert len(calls) == 1  # no retry


@pytest.mark.parametrize("policy, key, reason", [
    (ExternalTransferPolicy("deny"), KEY, "TRANSFER_NOT_ALLOWED"),
    (ALLOW, None, "NOT_CONFIGURED"),
    (ALLOW, "  ", "NOT_CONFIGURED"),
])
def test_disabled_router_never_calls_out(policy, key, reason):
    calls = []
    d = make(lambda r: httpx2.Response(200, json=jev()), policy=policy, key=key, calls=calls).route("질문")
    assert (d.route, d.source, d.reason) == ("DOCUMENT_SEARCH", "disabled", reason) and calls == []


def test_policy_is_fail_closed():
    assert ExternalTransferPolicy.from_env({}).mode == "deny"
    assert ExternalTransferPolicy.from_env({"EXTERNAL_LLM_TRANSFER": "yes"}).mode == "deny"
    assert ExternalTransferPolicy.from_env({"EXTERNAL_LLM_TRANSFER": " Synthetic_Only "}).question_allowed


def test_key_and_question_never_logged(caplog):
    caplog.set_level(logging.DEBUG)
    make(lambda r: httpx2.Response(200, json=jev())).route("비밀 질문 원문 X")
    make(lambda r: httpx2.Response(500, json={})).route("비밀 질문 원문 Y")
    text = caplog.text
    assert KEY not in text and "비밀 질문 원문" not in text and "confidence=0.93" in text
