"""R1 Dev38 로더·J0/J1 설정·지표·배치 실행기의 오프라인 테스트 (httpx2.MockTransport, 실제 네트워크·API 키 없음).

필요 의존성: ai/requirements-routing.txt. typesafe-sdk가 없으면 import 오류로 실패합니다(skip하지 않음).
"""

import copy
import json
import shutil

import httpx2
import pytest

from rag_routing import dataset as D
from rag_routing import evaluate as E
from rag_routing import experiments as X
from rag_routing import route_one as R

FAKE_KEY = "test-key-not-real"


@pytest.fixture(scope="module")
def items():
    return D.load_dev38()[0]


@pytest.fixture(scope="module")
def config():
    return X.load_config()


# ---------------------------------------------------------------- dataset

def test_dev38_matches_both_sources(items):
    assert len(items) == 38
    assert {i.route for i in items if i.source_dataset == "gold_v2"} == {"DOCUMENT_SEARCH"}
    assert {i.route for i in items if i.source_dataset == "content_v1"} == {"EVIDENCE_ANSWER"}
    content = D.content_v1_dev(D.CONTENT_JSON)
    gold = D.gold_v2_dev(D.GOLD_XLSX)
    assert len(content) == 8 and len(gold) == 30
    for i in items:
        src = content if i.source_dataset == "content_v1" else gold
        assert i.query == src[i.query_id]["query"] and i.query_type == src[i.query_id]["query_type"]
    assert not {i.query_id for i in items} & (D.GOLD_V2_HOLDOUT_IDS | D.CONTENT_V1_HOLDOUT_IDS)


def test_content_holdout_rows_are_not_read(tmp_path):
    doc = {"queries": [{"query_id": "X1", "split": "dev", "query": "q", "query_type": "content_fact"},
                       {"query_id": "X2", "split": "holdout"}]}  # holdout row without any other field
    path = tmp_path / "c.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    assert D.content_v1_dev(path) == {"X1": {"query": "q", "query_type": "content_fact"}}


def test_lf_hash_ignores_crlf_checkout(tmp_path):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_bytes(b'{\n "x": 1\n}\n')
    b.write_bytes(b'{\r\n "x": 1\r\n}\r\n')
    assert D.sha256_lf(a) == D.sha256_lf(b)


def _tampered(tmp_path, mutate):
    meta = json.loads(D.LABELS_PATH.read_text(encoding="utf-8"))
    mutate(meta)
    path = tmp_path / "labels.json"
    path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.mark.parametrize("mutate, message", [
    (lambda m: m["labels"][30].__setitem__("query", m["labels"][30]["query"] + " "), "differs"),
    (lambda m: m["labels"][0].__setitem__("route", "EVIDENCE_ANSWER"), "route counts"),
    (lambda m: m["labels"][0].__setitem__("route", "RETURN_DOCUMENTS"), "route must be"),
    (lambda m: m["labels"][0].__setitem__("query_id", "G031"), "holdout"),
    (lambda m: m["labels"].pop(), "exactly"),
    (lambda m: m["labels"].append(copy.deepcopy(m["labels"][0])), "duplicate"),
    (lambda m: m["sources"]["gold_v2"].__setitem__("sha256", "0" * 64), "Gold v2 workbook sha256"),
])
def test_loader_stops_on_any_mismatch(tmp_path, mutate, message):
    with pytest.raises(D.DatasetMismatch, match=message):
        D.load_dev38(_tampered(tmp_path, mutate))


def test_loader_stops_when_original_question_changes(tmp_path):
    doc = json.loads(D.CONTENT_JSON.read_text(encoding="utf-8"))
    next(q for q in doc["queries"] if q["query_id"] == "G050")["query"] += "?"
    changed = tmp_path / "content_v1.json"
    changed.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    labels = _tampered(tmp_path, lambda m: m["sources"]["content_v1"].__setitem__("sha256", D.sha256_lf(changed)))
    with pytest.raises(D.DatasetMismatch, match="G050"):
        D.load_dev38(labels, content_json=changed)


# ---------------------------------------------------------------- J0 / J1 config

def test_j0_j1_differ_only_by_examples(config):
    j0, j1 = config["experiments"]["J0"], config["experiments"]["J1"]
    assert j1["instructions"] == j0["instructions"] + j1["examples"]
    assert j0["examples"] is None and j1["examples_count"] == 6
    assert "가상 예시" not in j0["instructions"] and "→" not in j0["instructions"]
    assert j0["prompt_sha256"] != j1["prompt_sha256"]
    draft = json.loads(X.PROMPT_DRAFT.read_text(encoding="utf-8"))
    assert j1["instructions"] == draft["instructions"]
    assert config["common"]["criteria"] == draft["criteria"]


def test_frozen_config_is_reproducible(config, tmp_path):
    assert X.canonical(config) == X.canonical(X.build_config())
    assert config["data"]["labels_sha256_lf"] == D.sha256_lf(D.LABELS_PATH)
    tampered = tmp_path / "c.json"
    bad = copy.deepcopy(config)
    bad["common"]["timeout_s"] = 5
    tampered.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="differs"):
        X.load_config(tampered)
    with pytest.raises(FileExistsError):
        X.write_config(X.CONFIG_PATH)


# ---------------------------------------------------------------- metrics (pure)

def test_classification_metrics_with_failures():
    DS, EA = R.LABELS
    pairs = [(DS, DS)] * 8 + [(DS, EA)] + [(DS, None)] + [(EA, EA)] * 3 + [(EA, DS)]
    m = E.classification(pairs)
    assert m["n"] == 14 and m["correct"] == 11 and m["accuracy"] == round(11 / 14, 4)
    ds, ea = m["per_class"][DS], m["per_class"][EA]
    assert (ds["tp"], ds["predicted"], ds["support"]) == (8, 9, 10)
    assert ds["precision"] == round(8 / 9, 4) and ds["recall"] == 0.8
    assert (ea["tp"], ea["predicted"], ea["support"]) == (3, 4, 4) and ea["precision"] == 0.75 and ea["recall"] == 0.75
    assert m["macro_f1"] == round((ds["f1"] + ea["f1"]) / 2, 4)


def test_percentile_linear():
    assert E.percentile([], 50) is None
    assert E.percentile([10.0], 95) == 10.0
    assert E.percentile([1, 2, 3, 4], 50) == 2.5
    assert E.percentile(list(range(1, 21)), 95) == 19.1


def test_experiment_order_alternates():
    assert E.experiment_order(0) == ("J0", "J1") and E.experiment_order(1) == ("J1", "J0")


# ---------------------------------------------------------------- batch run with mock Jev

def choice(label, model="jev-test", usage=(50, 1)):
    other = next(x for x in R.LABELS if x != label) if label in R.LABELS else "DOCUMENT_SEARCH"
    return {"model": model, "usage": {"input_tokens": usage[0], "output_tokens": usage[1]},
            "answers": {"route": {"type": "choice", "choice": label, "confidence": 0.8,
                                  "probabilities": {label: 0.8, other: 0.2}}}}


def scripted_transport(items, calls, script):
    """script(query_id, experiment) -> httpx2.Response | Exception | None (None = 정답 응답)."""
    by_query = {i.query: i for i in items}

    def handler(request):
        body = json.loads(request.content)
        item = by_query[body["state"]]
        exp = "J1" if "가상 예시" in body["questions"]["route"]["instructions"] else "J0"
        calls.append((item.query_id, exp, body))
        action = script(item.query_id, exp)
        if isinstance(action, Exception):
            raise action
        return action or httpx2.Response(200, json=choice(item.route))
    return httpx2.MockTransport(handler)


def test_batch_run_records_every_outcome(items, config):
    def script(qid, exp):
        if exp == "J1":
            return None
        return {"G001": httpx2.Response(200, json=choice("EVIDENCE_ANSWER")),       # FALSE_EVIDENCE
                "G049": httpx2.Response(200, json=choice("DOCUMENT_SEARCH")),       # MISSED_EVIDENCE
                "G002": httpx2.ReadTimeout("slow"),                                  # TIMEOUT
                "G003": httpx2.ConnectError("down"),                                 # CONNECTION_ERROR
                "G004": httpx2.Response(503, json={"error": "busy"}),                # API_ERROR
                "G005": httpx2.Response(200, json={"model": "m", "answers": {}}),   # PARSE_ERROR (no usage)
                "G006": httpx2.Response(200, json={"model": "m", "usage": {}, "answers": {}}),  # no route answer
                "G007": httpx2.Response(200, json=choice("MAYBE")),                  # label outside
                "G018": httpx2.Response(200, json=choice("EVIDENCE_ANSWER")),
                }.get(qid)

    calls = []
    records = E.execute(items, config, FAKE_KEY, transport=scripted_transport(items, calls, script))
    assert len(calls) == len(records) == 76  # 문항 × 실험군, 재시도 없음
    assert [c[1] for c in calls[:4]] == ["J0", "J1", "J1", "J0"]
    assert all("가상 예시" not in c[2]["questions"]["route"]["instructions"] for c in calls if c[1] == "J0")
    assert {c[2]["model"] for c in calls} == {config["common"]["model_requested"]}

    rep = E.report(records)
    j0, j1 = rep["summary"]["J0"], rep["summary"]["J1"]
    assert j1["strict"]["accuracy"] == 1.0 and j1["failures"] == dict.fromkeys(j1["failures"], 0)
    assert j0["outcomes"] == {"CORRECT": 29, "FALSE_EVIDENCE": 2, "MISSED_EVIDENCE": 1, "TIMEOUT": 1,
                              "CONNECTION_ERROR": 1, "API_ERROR": 1, "PARSE_ERROR": 3}
    assert j0["failures"] == {"TIMEOUT": 1, "CONNECTION_ERROR": 1, "API_ERROR": 1, "PARSE_ERROR": 3}
    assert j0["strict"]["n"] == 38 and j0["strict"]["accuracy"] == round(29 / 38, 4)
    assert j0["answered"]["n"] == 32
    assert j0["confusion_matrix"] == {"DOCUMENT_SEARCH": {"DOCUMENT_SEARCH": 22, "EVIDENCE_ANSWER": 2, "FAILED": 6},
                                      "EVIDENCE_ANSWER": {"DOCUMENT_SEARCH": 1, "EVIDENCE_ANSWER": 7, "FAILED": 0}}
    assert j0["ambiguous"]["G018"]["outcome"] == "FALSE_EVIDENCE"
    api_err = next(r for r in records if r["experiment"] == "J0" and r["query_id"] == "G004")
    assert api_err["error"]["status"] == 503 and api_err["predicted"] is None
    assert j0["latency_ms"]["all"]["n"] == 38 and j0["latency_ms"]["answered"]["n"] == 32
    assert j0["latency_ms"]["all"]["p95"] is not None
    assert j1["tokens"] == {"input_total": 50 * 38, "output_total": 38, "calls_reporting": 38}
    assert j0["cost"] is None and j1["models"] == ["jev-test"] and j1["model_consistent"] is True
    cmp_ = rep["comparison"]
    assert cmp_["pairs"] == 38 and cmp_["only_J1"]["n"] == 9 and cmp_["only_J0"]["n"] == 0
    assert FAKE_KEY not in json.dumps(records, ensure_ascii=False)


def test_model_drift_is_flagged(items, config):
    def script(qid, exp):
        return httpx2.Response(200, json=choice("DOCUMENT_SEARCH", model="jev-a" if qid < "G010" else "jev-b"))
    records = E.execute(items, config, FAKE_KEY, ["J0"], transport=scripted_transport(items, [], script))
    s = E.summarize(records, "J0")
    assert s["models"] == ["jev-a", "jev-b"] and s["model_consistent"] is False


# ---------------------------------------------------------------- CLI guards (no network)

def test_plan_and_run_without_call_api_make_no_call(tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_text(f"{R.API_KEY_NAME}={FAKE_KEY}\n", encoding="utf-8")
    for cmd in ("plan", "run"):
        assert E.main([cmd, "--env-file", str(env), "--out", str(tmp_path / "out")]) == 0
        out = capsys.readouterr().out
        assert '"dry_run": true' in out and '"calls": 76' in out and FAKE_KEY not in out
    assert not (tmp_path / "out").exists()


def test_run_requires_matching_sha_and_key(tmp_path):
    env = tmp_path / ".env"
    env.write_text(f"{R.API_KEY_NAME}={FAKE_KEY}\n", encoding="utf-8")
    assert E.main(["run", "--call-api", "--sha256", "0" * 64, "--env-file", str(env),
                   "--out", str(tmp_path / "out")]) == 2
    sha = D.sha256_lf(X.CONFIG_PATH)
    assert E.main(["run", "--call-api", "--sha256", sha, "--env-file", str(tmp_path / "missing.env"),
                   "--out", str(tmp_path / "out")]) == 2
    assert not (tmp_path / "out").exists()


def test_write_result_refuses_key_and_overwrite(tmp_path):
    with pytest.raises(RuntimeError):
        E.write_result(tmp_path / "a", {"x": FAKE_KEY}, FAKE_KEY)
    E.write_result(tmp_path / "b", {"x": 1}, FAKE_KEY)
    with pytest.raises(FileExistsError):
        E.write_result(tmp_path / "b", {"x": 1}, FAKE_KEY)
    shutil.rmtree(tmp_path / "b")


# ---------------------------------------------------------------- Content v1 drift (resolution (a), 2026-11-11)

DRIFT = D.LABELS_PATH.parent / "source_drift_v1.json"


def test_content_file_drift_with_identical_dev_rows_passes_and_is_reported():
    """main #151 changed only G060 (holdout): the file hash differs from the label snapshot, Dev rows do not."""
    items, meta = D.load_dev38()
    check = meta["source_check"]["content_v1"]
    record = json.loads(DRIFT.read_text(encoding="utf-8"))["content_v1"]
    assert len(items) == 38 and check["dev_rows_match"] is True
    assert check["snapshot_sha256_lf"] == record["snapshot"]["sha256_lf"]  # past provenance kept, not rewritten
    assert check["dev_rows_digest"] == record["dev_rows_digest"]
    if not check["file_matches_snapshot"]:
        assert check["current_sha256_lf"] == D.sha256_lf(D.CONTENT_JSON)


def _content_variant(tmp_path, mutate):
    doc = json.loads(D.CONTENT_JSON.read_text(encoding="utf-8"))
    mutate(doc["queries"])
    path = tmp_path / "content_v1.json"
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return path


@pytest.mark.parametrize("mutate, message", [
    (lambda qs: next(q for q in qs if q["query_id"] == "G051").__setitem__("query_type", "other"), "G051"),
    (lambda qs: qs.remove(next(q for q in qs if q["query_id"] == "G054")), "G054: not a dev row"),
    (lambda qs: qs.append({"query_id": "G099", "split": "dev", "query": "추가 질문", "query_type": "content_fact"}),
     "exactly"),
    (lambda qs: next(q for q in qs if q["query_id"] == "G053").__setitem__("query", "공백만 다른 질문 "), "G053"),
])
def test_any_dev_row_change_still_fails(tmp_path, mutate, message):
    with pytest.raises(D.DatasetMismatch, match=message):
        D.load_dev38(content_json=_content_variant(tmp_path, mutate))


def test_holdout_only_change_passes(tmp_path):
    path = _content_variant(tmp_path, lambda qs: next(q for q in qs if q["split"] != "dev").__setitem__("answer", "x"))
    items, meta = D.load_dev38(content_json=path)
    assert len(items) == 38 and meta["source_check"]["content_v1"]["file_matches_snapshot"] is False
