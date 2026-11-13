"""교차 표현 평가셋 v1의 오프라인 검사 (API 호출 없음, 라우터 실행 없음).

- v0 보존·v1 해시 고정, 사용자 검수 결정 반영(X08·X26 수정, X05·X06·X12 유지, X14 HOLD)
- EVIDENCE_ANSWER 근거 인용문이 합성 PDF 원문에 그대로 있음
- Dev38과 근사 중복 없음, 표면 지름길(어미·식별자)이 v1에서 실제로 무너짐
"""

import glob
import json
from pathlib import Path
import re

import pytest

from pdf_parser.extract import extract_page_texts
from rag_routing import dataset as D

DS, EA = "DOCUMENT_SEARCH", "EVIDENCE_ANSWER"
LABELS_DIR = Path(D.ROOT) / "ai" / "rag_routing" / "labels"
V0 = LABELS_DIR / "cross_expression_draft_v0.json"
V1 = LABELS_DIR / "cross_expression_v1.json"
ID = re.compile(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+")


@pytest.fixture(scope="module")
def v1():
    return json.loads(V1.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def included(v1):
    return [i for i in v1["items"] if i["eval_status"] == "include"]


def test_v1_hash_frozen_and_v0_preserved(v1):
    recorded = (LABELS_DIR / "cross_expression_v1.json.sha256").read_text(encoding="utf-8").split()[0]
    assert D.sha256_lf(V1) == recorded
    assert v1["source"]["sha256_lf"] == D.sha256_lf(V0)
    v0 = json.loads(V0.read_text(encoding="utf-8"))
    assert v0["status"].startswith("DRAFT") and v0["eval_allowed"] is False


def test_review_decisions_applied(v1):
    by = {i["query_id"]: i for i in v1["items"]}
    assert by["X08"]["query"] == "안정성 시험 계획서는 어디서 확인할 수 있나요?" and by["X08"]["route"] == DS
    assert by["X26"]["query"] == "재발 방지 CAPA에 기록된 효과성 기준을 알려줘" and by["X26"]["route"] == EA
    assert by["X05"]["route"] == by["X06"]["route"] == EA and by["X12"]["route"] == DS
    x14 = by["X14"]
    assert x14["eval_status"] == "hold" and x14["review_status"] == "HOLD" and x14["evidence_status"] == "NOT_FOUND"
    v0 = {i["query_id"]: i for i in json.loads(V0.read_text(encoding="utf-8"))["items"]}
    assert x14["query"] == v0["X14"]["query"]  # 질문을 임의 수정하지 않음
    changed = {c["query_id"] for c in v1["changes_from_v0"] if c["field"] == "query"}
    assert changed == {"X08", "X26"}
    assert all(by[q]["query"] == v0[q]["query"] for q in by if q not in changed)
    assert not [c for c in v1["changes_from_v0"] if c["field"] == "route"]


def test_composition(v1, included):
    rows = v1["items"]
    assert len(rows) == 27 and len({i["query_id"] for i in rows}) == 27
    assert len({re.sub(r"\s+", "", i["query"]) for i in rows}) == 27
    assert all(i["route"] in (DS, EA) and i["label_basis"].strip() for i in rows)
    counts = {lab: sum(i["route"] == lab for i in included) for lab in (DS, EA)}
    assert counts == {DS: 14, EA: 12} == {k: v1["counts"]["include"][k] for k in (DS, EA)}
    pairs = {}
    for i in included:
        if i["pair_id"]:
            pairs.setdefault(i["pair_id"], set()).add(i["route"])
    assert len(pairs) == 6 and all(v == {DS, EA} for v in pairs.values())
    assert any("R0" in h["what"] for h in v1["exploration_history"])


def test_evidence_quotes_are_verbatim_in_pdfs(v1):
    cache = {}
    for i in v1["items"]:
        if i["route"] == EA and i["eval_status"] == "include":
            assert i["evidence_status"] == "FOUND" and i["evidence"], i["query_id"]
        for ev in i["evidence"]:
            if ev["doc_id"] not in cache:
                (f,) = glob.glob(str(Path(D.ROOT) / "backend" / "dummy_data" / f"{ev['doc_id']}_*.pdf"))
                cache[ev["doc_id"]] = extract_page_texts(Path(f).read_bytes())
            page = re.sub(r"\s+", " ", cache[ev["doc_id"]][ev["page"] - 1])
            assert re.sub(r"\s+", " ", ev["quote"]) in page, (i["query_id"], ev)


def _lcs(a, b):
    best, prev = 0, [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                best = max(best, cur[j])
        prev = cur
    return best


def test_no_near_duplicate_of_dev38(v1):
    dev = [re.sub(r"\s+", "", i.query) for i in D.load_dev38()[0]]
    for i in v1["items"]:
        q = re.sub(r"\s+", "", i["query"])
        assert max(_lcs(q, d) for d in dev) / len(q) < 0.7, i["query_id"]


def test_surface_shortcuts_collapse_on_v1(included):
    """Dev38에서 거의 완벽한 표면 지름길이 v1에서는 우연 수준 이하로 떨어져야 함 (라우터 실행 아님)."""
    dev = [(i.query, i.route) for i in D.load_dev38()[0]]
    cross = [(i["query"], i["route"]) for i in included]
    ending = lambda q: EA if re.search(r"\?\s*$", q) else DS  # noqa: E731
    ident = lambda q: DS if ID.search(q) else EA  # noqa: E731
    acc = lambda f, rows: sum(f(q) == r for q, r in rows) / len(rows)  # noqa: E731
    assert acc(ending, dev) == 1.0 and acc(ident, dev) > 0.95
    assert acc(ending, cross) <= 0.5 and acc(ident, cross) <= 0.5
