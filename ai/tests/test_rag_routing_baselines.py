"""R0 규칙 라우터 · G0 GPT-4o-mini 라우터(Mock) · 4개 비교군 비교의 오프라인 테스트. 실제 네트워크·API 키 없음.

필요 의존성: ai/requirements-routing.txt (openai·typesafe-sdk). 없으면 import 오류로 실패합니다(skip하지 않음).
"""

import json
from pathlib import Path
import re

import httpx
import pytest

from rag_routing import baselines as B
from rag_routing import dataset as D
from rag_routing import evaluate as E
from rag_routing import openai_router as G
from rag_routing import rule_router as RR

DS, EA = RR.DS, RR.EA
FAKE_KEY = "sk-test-not-real"


@pytest.fixture(scope="module")
def items():
    return D.load_dev38()[0]


# ---------------------------------------------------------------- R0

@pytest.mark.parametrize("query, route, rule", [
    ("세척 보고서는 어디에 있나요?", DS, "DOC_LOCATION"),
    ("어떤 문서에 허용 기준이 나오나요?", DS, "DOC_LOCATION"),
    ("교육 기록이 있나요?", DS, "DOC_LOCATION"),
    ("허용 기준 알려줘", EA, "ANSWER_VERB"),
    ("보고서 가져오고 결과도 정리해 줘", EA, "ANSWER_VERB"),
    ("시험 결과를 요약해 줘", EA, "ANSWER_VERB"),
    ("일탈은 언제 발견됐나요?", EA, "INFO_QUESTION"),
    ("측정값은 얼마였어?", EA, "INFO_QUESTION"),
    ("세척 밸리데이션 보고서 가져와", DS, "RETRIEVAL_VERB"),
    ("결과 요약 보고서 보여줘", DS, "RETRIEVAL_VERB"),
    ("교육 기록", DS, "DEFAULT"),
])
def test_rule_priority(query, route, rule):
    d = RR.classify(query)
    assert (d.route, d.rule) == (route, rule)


def test_rule_known_limits_are_real():
    # 정보 요청인데 '보여줘'만 보고 DOCUMENT_SEARCH (규칙 한계, docstring에 기록)
    assert RR.classify("함량 수용기준 보여줘").route == DS
    # 문서 요청인데 의문사 '무엇'으로 EVIDENCE_ANSWER
    assert RR.classify("재발 방지 CAPA 문서는 무엇인가요?").route == EA


def test_rule_router_has_no_dev38_specifics(items):
    src = Path(RR.__file__).read_text(encoding="utf-8")
    assert not re.search(r"\bG0\d\d\b", src)
    ids = {t for i in items for t in re.findall(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+", i.query)}
    assert not [t for t in ids if t in src]
    code = src.split('"""', 2)[2]  # rules only, without the docstring
    for i in items:
        q = re.sub(r"\s+", "", i.query)
        assert not any(q[k:k + 10] in re.sub(r"\s+", "", code) for k in range(max(1, len(q) - 9))), i.query_id


def test_run_r0_records_shape(items):
    recs = B.run_r0(items)
    assert len(recs) == 38 and all(r["predicted"] in (DS, EA) and r["rule"] for r in recs)
    s = E.summarize(recs, "R0")
    assert s["strict"]["n"] == 38 and s["failures"] == dict.fromkeys(s["failures"], 0)


# ---------------------------------------------------------------- G0 (mock OpenAI)

@pytest.fixture(scope="module")
def g0():
    return B.build_config()["g0"]


def completion(content, model=B.G0_MODEL, refusal=None, usage=(300, 7)):
    return {"id": "c", "object": "chat.completion", "created": 0, "model": model, "system_fingerprint": "fp_test",
            "choices": [{"index": 0, "finish_reason": "stop", "logprobs": None,
                         "message": {"role": "assistant", "content": content, "refusal": refusal}}],
            "usage": {"prompt_tokens": usage[0], "completion_tokens": usage[1], "total_tokens": sum(usage),
                      "prompt_tokens_details": {"cached_tokens": 0}}}


def mock_client(g0, items, script, calls):
    by_query = {i.query: i for i in items}

    def handler(request):
        body = json.loads(request.content)
        item = by_query[body["messages"][1]["content"]]
        calls.append((item.query_id, body))
        action = script(item)
        if isinstance(action, Exception):
            raise action
        return action or httpx.Response(200, json=completion(json.dumps({"route": item.route})))
    return G.make_client(FAKE_KEY, g0, http_client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_g0_prompt_reuses_j0_text_exactly(g0):
    jev = B.load_jev_config(B.JEV_CONFIG_PATH)
    sp = g0["system_prompt"]
    assert sp.startswith(jev["experiments"]["J0"]["instructions"])
    assert all(f"- {k}: {v}" in sp for k, v in jev["common"]["criteria"].items())
    assert "가상 예시" not in sp
    assert g0["response_format"]["json_schema"]["strict"] is True
    assert g0["response_format"]["json_schema"]["schema"]["properties"]["route"]["enum"] == [DS, EA]
    assert (g0["model"], g0["temperature"], g0["max_retries"]) == ("gpt-4o-mini-2024-07-18", 0, 0)


def test_g0_request_and_every_outcome(g0, items):
    def script(item):
        return {"G001": httpx.Response(200, json=completion('{"route": "EVIDENCE_ANSWER"}')),
                "G049": httpx.Response(200, json=completion('{"route": "DOCUMENT_SEARCH"}')),
                "G002": httpx.ReadTimeout("slow"),
                "G003": httpx.ConnectError("down"),
                "G004": httpx.Response(500, json={"error": {"message": "boom"}}),
                "G005": httpx.Response(200, json=completion(None, refusal="no")),
                "G006": httpx.Response(200, json=completion("not json")),
                "G007": httpx.Response(200, json=completion('{"route": "MAYBE"}')),
                }.get(item.query_id)

    calls = []
    with mock_client(g0, items, script, calls) as client:
        recs = G.run_all(items, g0, client)
    assert len(calls) == len(recs) == 38  # 재시도 없음
    body = calls[0][1]
    assert body["model"] == "gpt-4o-mini-2024-07-18" and body["temperature"] == 0 and body["max_tokens"] == 20
    assert body["response_format"] == G.SCHEMA and body["messages"][0]["content"] == g0["system_prompt"]
    s = E.summarize(recs, "G0")
    assert s["outcomes"] == {"CORRECT": 30, "FALSE_EVIDENCE": 1, "MISSED_EVIDENCE": 1, "TIMEOUT": 1,
                             "CONNECTION_ERROR": 1, "API_ERROR": 1, "PARSE_ERROR": 3}  # 38 - 8 scripted
    assert s["strict"]["accuracy"] == round(30 / 38, 4)
    by = {r["query_id"]: r for r in recs}
    assert by["G004"]["error"]["status"] == 500 and by["G005"]["error"]["type"] == "Refusal"
    assert by["G001"]["cost_usd"] == round(300 * 0.15 / 1e6 + 7 * 0.60 / 1e6, 8)
    assert by["G002"]["cost_usd"] is None and by["G002"]["predicted"] is None
    assert FAKE_KEY not in json.dumps(recs)


def test_max_cost_upper_bound_is_conservative(g0, items):
    est = B.max_cost_g0(items, g0)
    assert est["calls"] == 38 and est["output_tokens_upper"] == 38 * 20
    assert est["input_tokens_upper"] >= sum(len(g0["system_prompt"]) + len(i.query) for i in items)
    assert est["usd_upper"] < 0.05


# ---------------------------------------------------------------- cross-expression draft

CROSS = Path(D.ROOT) / "ai" / "rag_routing" / "labels" / "cross_expression_draft_v0.json"


def test_cross_expression_draft_is_separate_and_unreviewed(items):
    doc = json.loads(CROSS.read_text(encoding="utf-8"))
    rows = doc["items"]
    assert doc["eval_allowed"] is False and doc["status"].startswith("DRAFT")
    assert all(r["review_status"] == "DRAFT" and r["reviewer"] is None for r in rows)
    assert 20 <= len(rows) <= 30 and len({r["query_id"] for r in rows}) == len(rows)
    assert all(r["query_id"].startswith("X") and r["proposed_route"] in (DS, EA) and r["rationale"] for r in rows)
    counts = {lab: sum(r["proposed_route"] == lab for r in rows) for lab in (DS, EA)}
    assert counts == {k: doc["counts"][k] for k in (DS, EA)} and min(counts.values()) >= len(rows) // 3
    kinds = set(doc["breaks_shortcut_values"])
    assert all(set(r["breaks_shortcut"]) <= kinds for r in rows)
    # 요구한 다섯 유형이 모두 있음
    assert any(r["proposed_route"] == EA and r["form"] == "imperative" for r in rows)
    assert any(r["proposed_route"] == DS and r["form"] == "interrogative" for r in rows)
    assert any(r["proposed_route"] == EA and r["has_identifier"] for r in rows)
    assert any(r["proposed_route"] == DS and not r["has_identifier"] for r in rows)
    pairs = {}
    for r in rows:
        if r["pair_id"]:
            pairs.setdefault(r["pair_id"], set()).add(r["proposed_route"])
    assert len(pairs) >= 5 and all(v == {DS, EA} for v in pairs.values())
    # Dev38 원문의 복사·근사 중복 아님: 문항 길이의 70% 이상이 Dev38 한 문항과 연속으로 겹치면 실패.
    # (같은 주제를 다른 출력 형태로 묻는 대조 표현이라 식별자·짧은 주제 어구 공유는 허용)
    dev = [re.sub(r"\s+", "", i.query) for i in items]
    for r in rows:
        q = re.sub(r"\s+", "", r["query"])
        worst = max(B_longest_shared(q, d) for d in dev)
        assert worst / len(q) < 0.7, (r["query_id"], worst)


def B_longest_shared(a: str, b: str) -> int:
    best, prev = 0, [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                best = max(best, cur[j])
        prev = cur
    return best


# ---------------------------------------------------------------- comparison

def test_mcnemar_exact():
    assert B.mcnemar_exact(0, 0) == 1.0 and B.mcnemar_exact(1, 0) == 1.0
    assert B.mcnemar_exact(5, 0) == 0.0625 and B.mcnemar_exact(6, 1) == 0.125


def test_paired_and_costs():
    def rec(arm, q, ok, tin=None, cost=None):
        return {"experiment": arm, "query_id": q, "outcome": "CORRECT" if ok else "FALSE_EVIDENCE",
                "input_tokens": tin, "output_tokens": 0 if tin else None, "cost_usd": cost}
    a = [rec("J0", "q1", True, 1000), rec("J0", "q2", False, 1000), rec("J0", "q3", True, 1000)]
    b = [rec("G0", "q1", True, 300, 0.001), rec("G0", "q2", True, 300, 0.002), rec("G0", "q3", False, 300, None)]
    p = B.paired(a, b)
    assert p["only_first_correct"] == ["q3"] and p["only_second_correct"] == ["q2"] and p["both_correct"] == 1
    assert B.arm_cost("J0", a)["usd"] == round(3000 * 42 / 1e9, 8)
    g = B.arm_cost("G0", b)
    assert g["usd"] == 0.003 and g["calls_with_cost"] == 2
    assert B.arm_cost("R0", a)["usd"] == 0.0


def test_jev_results_are_read_only_and_hash_checked(monkeypatch, tmp_path):
    """The real result JSON is a git-ignored local artifact, so the hash guard is checked on a stand-in file."""
    results = tmp_path / "results.json"
    results.write_text('{"records": [{"experiment": "J0", "query_id": "G001"}]}', encoding="utf-8")
    monkeypatch.setattr(B, "JEV_RESULTS", results)
    monkeypatch.setattr(B, "JEV_RESULTS_SHA256", B.sha256_raw(results))
    assert B.load_jev_records() == [{"experiment": "J0", "query_id": "G001"}]
    results.write_text('{"records": []}', encoding="utf-8")  # any change after the recorded hash
    with pytest.raises(ValueError, match="changed"):
        B.load_jev_records()
    if Path(B.__file__).resolve().parents[2].joinpath(
            "storage/rag/query-routing/r1-dev38-20261111T052008Z/results.json").exists():
        monkeypatch.undo()
        assert len(B.load_jev_records()) == 76  # the real recorded run, where the local artifact exists


def test_frozen_config_reproducible():
    assert B.canonical(B.load_config()) == B.canonical(B.build_config())
    with pytest.raises(FileExistsError):
        B.write_config()


def test_g0_run_guards_without_network(tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_text(f"{G.API_KEY_NAME}={FAKE_KEY}\n", encoding="utf-8")
    assert B.main(["run-g0", "--env-file", str(env), "--out", str(tmp_path / "o")]) == 0  # no --call-api → plan
    out = capsys.readouterr().out
    assert '"dry_run": true' in out and FAKE_KEY not in out
    assert B.main(["run-g0", "--call-api", "--sha256", "0" * 64, "--env-file", str(env),
                   "--out", str(tmp_path / "o")]) == 2
    assert not (tmp_path / "o").exists()
