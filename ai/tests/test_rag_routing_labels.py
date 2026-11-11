"""R1 Jev 라우팅 라벨 파일·프롬프트 초안의 오프라인 검사 (네트워크·API 키 없음).

- 라벨: Dev38만(Gold v2 dev 30 + Content v1 dev 8), Holdout 없음, 30/8, 라벨 값·근거 필수, G018 모호성 기록.
- Gold v2 질문 원문은 Worktree의 워크북과 같아야 함(holdout을 파싱하지 않는 rag_step1.gold.load_dev_gold 사용).
- 프롬프트: 라벨 일치, Dev38 문항 ID·식별자·긴 원문 조각이 들어가지 않음(평가 문항 누출·과적합 방지).
"""

import json
from pathlib import Path
import re

import pytest

from rag_routing import route_one as R

ROOT = Path(__file__).resolve().parents[2]
LABELS = ROOT / "ai" / "rag_routing" / "labels" / "route_labels_dev38_v1.json"
PROMPT = ROOT / "ai" / "rag_routing" / "prompts" / "router_prompt_v1_draft.json"
GOLD_XLSX = ROOT / "backend" / "dummy_data" / "AuditFlow_AI_문서더미_109건.xlsx"
CONTENT_DEV = {"G049", "G050", "G051", "G053", "G054", "G056", "G058", "G059"}
HOLDOUT = {f"G{n:03d}" for n in range(31, 49)} | {"G052", "G055", "G057", "G060"}
MAX_SHARED_CHARS = 9  # 프롬프트와 Dev38 질문이 공백 제외 10자 이상 연속으로 겹치면 실패


@pytest.fixture(scope="module")
def labels():
    return json.loads(LABELS.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def prompt():
    return json.loads(PROMPT.read_text(encoding="utf-8"))


def test_dev38_ids_counts_and_no_holdout(labels):
    rows = labels["labels"]
    ids = [r["query_id"] for r in rows]
    assert len(ids) == len(set(ids)) == 38
    assert {i for i, r in zip(ids, rows) if r["source_dataset"] == "gold_v2"} == {f"G{n:03d}" for n in range(1, 31)}
    assert {i for i, r in zip(ids, rows) if r["source_dataset"] == "content_v1"} == CONTENT_DEV
    assert not set(ids) & HOLDOUT
    assert all(r["split"] == "dev" for r in rows)
    assert labels["counts"] == {"DOCUMENT_SEARCH": 30, "EVIDENCE_ANSWER": 8, "total": 38}


def test_every_label_valid_with_rationale(labels):
    for r in labels["labels"]:
        assert r["route"] in R.LABELS
        assert r["confidence"] in ("high", "medium", "low")
        assert r["rationale"].strip() and r["query"].strip()
    by_id = {r["query_id"]: r for r in labels["labels"]}
    assert all(by_id[i]["route"] == "EVIDENCE_ANSWER" for i in CONTENT_DEV)
    g018 = by_id["G018"]
    assert g018["route"] == "DOCUMENT_SEARCH" and g018["confidence"] == "low" and g018["ambiguity_note"]


def test_gold_v2_questions_match_workbook(labels):
    from rag_step1.gold import load_dev_gold
    dev = {q.query_id: q for q in load_dev_gold(GOLD_XLSX).queries}
    assert labels["sources"]["gold_v2"]["sha256"] == __import__("hashlib").sha256(GOLD_XLSX.read_bytes()).hexdigest()
    for r in labels["labels"]:
        if r["source_dataset"] == "gold_v2":
            assert r["query"] == dev[r["query_id"]].query
            assert r["query_type"] == dev[r["query_id"]].query_type


def test_prompt_labels_match(prompt):
    assert tuple(prompt["labels"]) == R.LABELS
    assert set(prompt["criteria"]) == set(R.LABELS)
    assert all(v.strip() for v in prompt["criteria"].values()) and prompt["instructions"].strip()


def _prompt_text(prompt) -> str:
    return prompt["instructions"] + "\n" + "\n".join(prompt["criteria"].values())


def _longest_shared(a: str, b: str) -> int:
    best, prev = 0, [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                best = max(best, cur[j])
        prev = cur
    return best


def test_prompt_does_not_leak_dev38(labels, prompt):
    text = _prompt_text(prompt)
    compact = re.sub(r"\s+", "", text)
    identifiers = {t for r in labels["labels"] for t in re.findall(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+", r["query"])}
    assert identifiers  # e.g. CHG-2507, RM-17, EQ-VAL-041
    assert not [t for t in identifiers if t in text]
    assert not re.search(r"\bG0\d\d\b", text)
    for r in labels["labels"]:
        assert _longest_shared(re.sub(r"\s+", "", r["query"]), compact) <= MAX_SHARED_CHARS, r["query_id"]


def test_prompt_avoids_label_name_word(prompt):
    assert "근거" not in _prompt_text(prompt)
