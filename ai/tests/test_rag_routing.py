"""R1 Jev 라우팅 단일 호출 스크립트의 오프라인 테스트 (httpx2.MockTransport, 실제 네트워크·API 키 없음).

필요 의존성: ai/requirements-routing.txt (typesafe-sdk가 없으면 import 오류로 실패합니다. skip하지 않습니다).
"""

import json

import httpx2
import pytest

from rag_routing import route_one as R

FAKE_KEY = "test-key-not-real"


def answer(label="EVIDENCE_ANSWER"):
    other = next(x for x in R.LABELS if x != label)
    return {"model": "jev-test", "usage": {"input_tokens": 40, "output_tokens": 1},
            "answers": {"route": {"type": "choice", "choice": label, "confidence": 0.9,
                                  "probabilities": {label: 0.9, other: 0.1}}}}


def transport(status, body, calls):
    def handler(request):
        calls.append(json.loads(request.content))
        return httpx2.Response(status, json=body)
    return httpx2.MockTransport(handler)


def test_success_records_label_model_usage_and_latency():
    calls = []
    rec = R.run_once(R.DEFAULT_QUERY, "EVIDENCE_ANSWER", api_key=FAKE_KEY, transport=transport(200, answer(), calls))
    assert len(calls) == 1
    assert rec["label"] == "EVIDENCE_ANSWER" and rec["correct"] is True and rec["error"] is None
    assert rec["model_requested"] == R.MODEL and rec["model_response"] == "jev-test"
    assert rec["usage"] == {"input_tokens": 40, "output_tokens": 1}
    assert rec["latency_ms"] is not None and rec["sdk_version"] == "0.7.5"
    assert rec["cost"] is None and rec["marker"] == R.MARKER


def test_request_sends_both_labels_as_choice():
    calls = []
    R.run_once(R.DEFAULT_QUERY, "EVIDENCE_ANSWER", api_key=FAKE_KEY, transport=transport(200, answer(), calls))
    assert set(json.dumps(calls[0], ensure_ascii=False).split('"')) >= set(R.LABELS)


def test_wrong_label_is_recorded_not_raised():
    rec = R.run_once(R.DEFAULT_QUERY, "EVIDENCE_ANSWER", api_key=FAKE_KEY,
                     transport=transport(200, answer("DOCUMENT_SEARCH"), []))
    assert rec["label"] == "DOCUMENT_SEARCH" and rec["correct"] is False and rec["error"] is None


@pytest.mark.parametrize("status", [429, 500, 503])
def test_api_error_is_recorded_once_without_retry(status):
    calls = []
    rec = R.run_once(R.DEFAULT_QUERY, "EVIDENCE_ANSWER", api_key=FAKE_KEY,
                     transport=transport(status, {"error": "boom"}, calls))
    assert len(calls) == 1
    assert rec["error"]["status"] == status and rec["label"] is None


def test_api_key_never_in_record():
    rec = R.run_once(R.DEFAULT_QUERY, "EVIDENCE_ANSWER", api_key=FAKE_KEY, transport=transport(200, answer(), []))
    assert FAKE_KEY not in json.dumps(rec, ensure_ascii=False)


def test_load_api_key_reads_only_the_given_file(tmp_path, monkeypatch):
    monkeypatch.setenv(R.API_KEY_NAME, "from-shell")
    assert R.load_api_key(tmp_path / "missing.env") is None
    env = tmp_path / ".env"
    env.write_text(f"{R.API_KEY_NAME}=\n", encoding="utf-8")
    assert R.load_api_key(env) is None
    env.write_text(f"{R.API_KEY_NAME}={FAKE_KEY}\n", encoding="utf-8")
    assert R.load_api_key(env) == FAKE_KEY


def test_dry_run_makes_no_call_and_hides_key(tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_text(f"{R.API_KEY_NAME}={FAKE_KEY}\n", encoding="utf-8")
    assert R.main(["--env-file", str(env), "--out", str(tmp_path / "out")]) == 0
    out = capsys.readouterr().out
    assert FAKE_KEY not in out and '"api_key_present": true' in out and '"dry_run": true' in out
    assert not (tmp_path / "out").exists()


def test_call_api_without_key_stops(tmp_path):
    assert R.main(["--call-api", "--env-file", str(tmp_path / "missing.env"), "--out", str(tmp_path / "out")]) == 2
    assert not (tmp_path / "out").exists()
