"""Holdout22 로더·평가 준비와 운영 후보 설정(J0-ops)의 오프라인 테스트.

실제 Holdout 원문은 읽지 않습니다: 로더는 합성 fixture(임시 xlsx·json)로만 검사합니다. 네트워크·API 키 없음.
"""

import json

import pytest
from openpyxl import Workbook

from rag_routing import baselines as B
from rag_routing import holdout_eval as H
from rag_routing.dataset import sha256_bytes, sha256_lf

HEADER = ("query_id", "query", "query_type", "relevant_doc_ids", "hard_negative_doc_ids", "metadata_filters",
          "expected_route", "split", "eval_status")


def fixture(tmp_path, gold_rows, content_rows):
    book = Workbook()
    ws = book.active
    ws.title = "Gold Set"
    ws.append(HEADER)
    for r in gold_rows:
        ws.append(r)
    xlsx = tmp_path / "gold.xlsx"
    book.save(xlsx)
    cj = tmp_path / "content.json"
    cj.write_text(json.dumps({"queries": content_rows}, ensure_ascii=False), encoding="utf-8")
    return xlsx, cj, (sha256_bytes(xlsx.read_bytes()), sha256_lf(cj))


def g(qid, split="holdout", qtype="document_by_id", text=None):
    return (qid, text or f"합성 문서 요청 {qid}", qtype, "DOC-001", "", "{}", "RETURN_DOCUMENTS", split, "include")


def c(qid, split="holdout", qtype="content_fact", category="날짜"):
    return {"query_id": qid, "split": split, "query": f"합성 사실 질문 {qid}?", "query_type": qtype, "category": category}


def test_loader_reads_only_holdout_and_labels_by_preregistered_rule(tmp_path):
    xlsx, cj, hashes = fixture(tmp_path, [g("D1", split="dev"), g("H1"), g("H2", qtype="multi_document")],
                               [c("C0", split="dev"), c("C1"), c("G060", category="판단 원칙")])
    items = H.load_holdout(xlsx, cj, "include", hashes=hashes, expected={"gold_v2": 2, "content_v1": 2})
    assert [(i.query_id, i.route) for i in items] == [("H1", "DOCUMENT_SEARCH"), ("H2", "DOCUMENT_SEARCH"),
                                                     ("C1", "EVIDENCE_ANSWER"), ("G060", "EVIDENCE_ANSWER")]
    excl = H.load_holdout(xlsx, cj, "exclude", hashes=hashes, expected={"gold_v2": 2, "content_v1": 2})
    assert "G060" not in {i.query_id for i in excl}


@pytest.mark.parametrize("gold, content, match", [
    ([g("H1", qtype="new_type")], [c("C1")], "query_type outside"),
    ([g("H1")], [c("C1", qtype="other")], "query_type outside"),
    ([g("H1"), g("H1")], [c("C1")], "counts|duplicate"),
])
def test_loader_stops_without_echoing_text(tmp_path, gold, content, match):
    xlsx, cj, hashes = fixture(tmp_path, gold, content)
    with pytest.raises(H.HoldoutError, match=match) as exc:
        H.load_holdout(xlsx, cj, "include", hashes=hashes, expected={"gold_v2": len(gold), "content_v1": 1})
    assert "합성" not in str(exc.value)


def test_hash_change_stops(tmp_path):
    xlsx, cj, _ = fixture(tmp_path, [g("H1")], [c("C1")])
    with pytest.raises(H.HoldoutError, match="sha256"):
        H.load_holdout(xlsx, cj, "include", expected={"gold_v2": 1, "content_v1": 1})  # real hashes expected


def test_leak_check_and_digest(tmp_path):
    xlsx, cj, hashes = fixture(tmp_path, [g("H1")], [c("C1")])
    items = H.load_holdout(xlsx, cj, "include", hashes=hashes, expected={"gold_v2": 1, "content_v1": 1})
    H.leak_check(json.dumps({"query_id": "H1"}), items)
    with pytest.raises(H.HoldoutError, match="leaked"):
        H.leak_check(json.dumps({"x": items[0].query}, ensure_ascii=False), items)
    assert len(H.text_digest(items)) == 64 and H.text_digest(items) == H.text_digest(list(items))


def test_ops_candidate_only_pins_the_model():
    ops = H.load_frozen(H.OPS_PATH, H.build_ops)
    jev = B.load_jev_config(B.JEV_CONFIG_PATH)
    assert ops["model"]["requested"] == "jev-1.14.0" and ops["model"]["pinning_verified_by_call"] is False
    assert ops["prompt"]["instructions"] == jev["experiments"]["J0"]["instructions"]
    assert ops["prompt"]["criteria"] == jev["common"]["criteria"]
    assert ops["prompt"]["prompt_sha256"] == jev["experiments"]["J0"]["prompt_sha256"]
    assert ops["timeout_s"] == jev["common"]["timeout_s"] and ops["fallback"]["route"] == "DOCUMENT_SEARCH"
    assert ops["confidence_threshold"] is None and ops["status"].startswith("DRAFT")
    assert H.ops_as_eval_config(ops)["experiments"]["J0"]["instructions"] == ops["prompt"]["instructions"]


def test_holdout_config_blocks_run_until_g060_decided(tmp_path):
    cfg = H.build_config()
    assert cfg["data"]["g060"]["decision"] is None and H.G060_DECISION is None
    assert cfg["arms"]["J0-ops"]["primary"] is True and cfg["arms"]["G0"]["config_sha256_lf"] == sha256_lf(B.CONFIG_PATH)
    assert not H.CONFIG_PATH.exists()  # 결정 전에는 고정하지 않음
    assert H.main(["run", "--call-api", "--sha256", "0" * 64, "--out", str(tmp_path / "o")]) == 2
    assert not (tmp_path / "o").exists()
