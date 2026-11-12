"""교차 표현 v1 실행기(R0·J0·G0)의 오프라인 테스트. Jev·OpenAI는 Mock 전송만 사용 (실제 네트워크·API 키 없음).

필요 의존성: ai/requirements-routing.txt (typesafe-sdk·openai). 없으면 import 오류로 실패합니다(skip하지 않음).
"""

import json
from pathlib import Path

import httpx
import httpx2
import pytest

from rag_routing import baselines as B
from rag_routing import cross_eval as C
from rag_routing import dataset as D
from rag_routing import openai_router as G
from rag_routing import route_one as R

FAKE = "key-not-real"


@pytest.fixture(scope="module")
def items():
    return C.load_cross()[0]


def test_include_set_is_26_without_x14(items):
    assert len(items) == 26 and "X14" not in {i.query_id for i in items}
    assert {lab: sum(i.route == lab for i in items) for lab in R.LABELS} == C.EXPECTED


def test_tampered_cross_file_is_refused(tmp_path):
    doc = json.loads(C.CROSS_PATH.read_text(encoding="utf-8"))
    doc["items"][0]["route"] = "DOCUMENT_SEARCH"
    bad = tmp_path / "c.json"
    bad.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(C.CrossMismatch, match="sha256"):
        C.load_cross(bad)


def test_no_evidence_probe_mirrors_v1_x14():
    probe = json.loads((C.CROSS_PATH.parent / "no_evidence_probes_v0.json").read_text(encoding="utf-8"))
    v1 = {i["query_id"]: i for i in json.loads(C.CROSS_PATH.read_text(encoding="utf-8"))["items"]}
    assert probe["source"]["sha256_lf"] == C.CROSS_SHA256_LF == D.sha256_lf(C.CROSS_PATH)
    (x,) = probe["items"]
    assert x["query_id"] == "X14" and x["query"] == v1["X14"]["query"] and x["route"] == v1["X14"]["route"]
    assert v1["X14"]["eval_status"] == "hold"


def test_config_reuses_frozen_arms_unchanged():
    cfg = C.load_config()
    jev = B.load_jev_config(B.JEV_CONFIG_PATH)
    base = B.load_config()
    assert cfg["arms"]["J0"]["prompt_sha256"] == jev["experiments"]["J0"]["prompt_sha256"]
    assert cfg["arms"]["G0"]["system_prompt_sha256"] == base["g0"]["system_prompt_sha256"]
    assert cfg["arms"]["R0"]["source_sha256_lf"] == base["r0"]["source_sha256_lf"]
    assert cfg["calls"] == {"J0": 26, "G0": 26, "total_api": 52}
    with pytest.raises(FileExistsError):
        C.write_config()


def jev_transport(items, calls, wrong=()):
    by = {i.query: i for i in items}

    def handler(request):
        body = json.loads(request.content)
        it = by[body["state"]]
        calls.append(("J0", it.query_id, body))
        label = next(x for x in R.LABELS if x != it.route) if it.query_id in wrong else it.route
        return httpx2.Response(200, json={"model": "jev-1.14.0", "usage": {"input_tokens": 900, "output_tokens": 40},
                                          "answers": {"route": {"type": "choice", "choice": label, "confidence": 0.9,
                                                                "probabilities": {label: 0.9}}}})
    return httpx2.MockTransport(handler)


def openai_http(items, calls, wrong=(), timeout=()):
    by = {i.query: i for i in items}

    def handler(request):
        body = json.loads(request.content)
        it = by[body["messages"][1]["content"]]
        calls.append(("G0", it.query_id, body))
        if it.query_id in timeout:
            raise httpx.ReadTimeout("slow")
        label = next(x for x in R.LABELS if x != it.route) if it.query_id in wrong else it.route
        return httpx.Response(200, json={
            "id": "c", "object": "chat.completion", "created": 0, "model": B.G0_MODEL, "system_fingerprint": "fp",
            "choices": [{"index": 0, "finish_reason": "stop", "logprobs": None,
                         "message": {"role": "assistant", "content": json.dumps({"route": label}), "refusal": None}}],
            "usage": {"prompt_tokens": 560, "completion_tokens": 7, "total_tokens": 567}})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_run_interleaves_and_reports(items):
    from typesafe_sdk import TypeSafeClient
    jev, g0 = B.load_jev_config(B.JEV_CONFIG_PATH), B.load_config()["g0"]
    calls = []
    with TypeSafeClient(api_key=FAKE, model=jev["common"]["model_requested"], base_url=jev["common"]["base_url"],
                        retry=R.no_retry(), transport=jev_transport(items, calls, wrong={"X05"})) as jc, \
            G.make_client(FAKE, g0, http_client=openai_http(items, calls, wrong={"X11"}, timeout={"X20"})) as gc:
        j0, g0r = C.run_api(items, jev, g0, jc, gc)
    assert len(calls) == 52 and [c[0] for c in calls[:4]] == ["J0", "G0", "G0", "J0"]
    assert all("가상 예시" not in c[2]["questions"]["route"]["instructions"] for c in calls if c[0] == "J0")
    assert all(c[2]["messages"][0]["content"] == g0["system_prompt"] for c in calls if c[0] == "G0")
    r0 = B.run_r0(items)
    rep = C.report({"R0": r0, "J0": j0, "G0": g0r}, items)
    assert rep["summary"]["J0"]["strict"]["correct"] == 25 and rep["summary"]["G0"]["strict"]["correct"] == 24
    assert rep["summary"]["G0"]["failures"]["TIMEOUT"] == 1
    p = rep["paired"]["J0_vs_G0"]
    assert set(p["only_first_correct"]) == {"X11", "X20"} and p["only_second_correct"] == ["X05"]
    r0_wrong = {r["query_id"] for r in r0 if r["outcome"] != "CORRECT"}
    assert {row["query_id"] for row in rep["r0_failures"]} == r0_wrong
    assert all(set(row) >= {"R0", "J0", "G0", "query"} for row in rep["r0_failures"])
    assert FAKE not in json.dumps(rep, ensure_ascii=False)


def test_plan_makes_no_call_and_hides_keys(tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_text(f"{R.API_KEY_NAME}={FAKE}\n{G.API_KEY_NAME}={FAKE}\n", encoding="utf-8")
    assert C.main(["plan", "--env-file", str(env), "--out", str(tmp_path / "o")]) == 0
    out = capsys.readouterr().out
    assert FAKE not in out and '"dry_run": true' in out and '"total_api": 52' in out
    assert C.main(["run", "--call-api", "--sha256", "0" * 64, "--env-file", str(env), "--out", str(tmp_path / "o")]) == 2
    assert not Path(tmp_path / "o").exists()
