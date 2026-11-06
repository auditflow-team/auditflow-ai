"""평가용 시나리오(tests/e2e/scenarios.json) 라벨을 합성 데이터 xlsx(정본)와 대조합니다.

시나리오를 실행하는 테스트가 아니라 **라벨이 데이터와 어긋나지 않았는지** 확인하는 테스트입니다.
DB·LLM·검색 모듈 없이 돕니다 (openpyxl만 필요).
"""

import json
import sys
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from app.master_data import EVIDENCE_TYPES, departments_for, evidence_code_for  # noqa: E402
XLSX = ROOT / "backend/dummy_data/AuditFlow_AI_문서더미_109건.xlsx"
SCENARIOS = json.loads((Path(__file__).parent / "scenarios.json").read_text(encoding="utf-8"))["scenarios"]
SCOPE = (("product_code", "제품ID"), ("lot_code", "Lot ID"), ("change_number", "변경번호"))
PASS_VALUES = {"공통", "해당 없음"}


@pytest.fixture(scope="module")
def docs():
    wb = openpyxl.load_workbook(XLSX, read_only=True)
    rows = list(wb["문서목록"].iter_rows(values_only=True))
    head = rows[5]
    out = {r[0]: dict(zip(head, r)) for r in rows[6:] if r and r[0]}
    gold = [r for r in wb["Gold Set"].iter_rows(values_only=True) if r and r[0]][1:]
    return out, gold


def passes_scope(doc: dict, scope: dict) -> bool:
    """contracts §3.1: 확정 범위 null = 제한 없음, 문서 '공통'·'해당 없음' = 통과."""
    for field, col in SCOPE:
        want, have = scope[field], doc[col]
        if want is not None and have not in PASS_VALUES and have != want:
            return False
    return True


def rule_code(doc: dict) -> str | None:
    code = doc["기대 오류 코드"]
    return None if code in (None, "-", "") else code


def defense(doc: dict, scope: dict) -> str:
    """이 함정을 막는 방어선.

    - filter: 확정 범위 필터에서 빠짐 (검색 결과에 안 나와야 함)
    - rule: 필터는 통과하지만 Rule Engine이 막음 (WRONG_VERSION, UNAPPROVED, RESTRICTED, DOC_MISSING)
    - rank_only: 필터·규칙 모두 통과 → 검색 순위와 사람 판단에만 의존
      xlsx의 SCOPE_MISMATCH는 메인 시나리오 범위 기준이라, Action Item 범위가 '제한 없음'이면
      Rule Engine도 같은 범위 칸으로 검사하므로(contracts §3.1) 막지 못함 → rank_only
    """
    if not passes_scope(doc, scope):
        return "filter"
    code = rule_code(doc)
    return "rule" if code and code != "SCOPE_MISMATCH" else "rank_only"


ITEMS = [(s, ai) for s in SCENARIOS for ai in s["action_items"]]
IDS = [f'{s["id"]}-{ai["key"]}' for s, ai in ITEMS]


def test_shape():
    assert len({s["id"] for s in SCENARIOS}) == len(SCENARIOS)
    assert {s["split"] for s in SCENARIOS} <= {"dev", "test"}
    for s, ai in ITEMS:
        assert s["request_text"].startswith("[요청]")
        assert set(ai["confirmed_scope"]) == {f for f, _ in SCOPE} == set(ai["extracted_scope"])


@pytest.mark.parametrize("s,ai", ITEMS, ids=IDS)
def test_labels_match_xlsx(docs, s, ai):
    catalog, _ = docs
    every = ai["relevant"] + ai["related_ok"] + ai["hard_negatives"]
    assert len(every) == len(set(every)), "같은 문서가 두 번 라벨됨"
    for d in every:
        assert d in catalog, f"{d}가 xlsx에 없음"
    for d in ai["relevant"]:
        assert passes_scope(catalog[d], ai["confirmed_scope"]), f"정답 {d}가 확정 범위 필터에 걸림"
        assert rule_code(catalog[d]) is None, f"정답 {d}에 기대 오류 코드가 있음"
    for d in ai["related_ok"]:
        assert passes_scope(catalog[d], ai["confirmed_scope"]), f"참고 {d}가 확정 범위 필터에 걸림"


@pytest.mark.parametrize("s,ai", ITEMS, ids=IDS)
def test_extracted_scope_is_literally_in_request(s, ai):
    """추출 기대값은 요청문에 그대로 적힌 값만 (Action Item 추출 규칙과 같음)."""
    for field, _ in SCOPE:
        v = ai["extracted_scope"][field]
        assert v is None or v in s["request_text"]


def test_expect_empty_has_no_candidate(docs):
    catalog, _ = docs
    for s, ai in ITEMS:
        if not ai.get("expect_empty"):
            continue
        codes = set(ai["evidence_type_codes"])
        hits = [d for d, row in catalog.items() if evidence_code_for(row["문서유형"], row["문서번호"]) in codes and passes_scope(row, ai["confirmed_scope"])]
        assert hits == [], f'{s["id"]}: 빈 결과여야 하는데 후보가 있음 {hits}'


def test_hard_negative_kinds_cover_each_defense(docs):
    """함정마다 어느 방어선이 막는지 분류: 범위 필터 / Rule Engine / (둘 다 아님 = 검색 순위·사람 판단)."""
    catalog, _ = docs
    kinds = {"filter": 0, "rule": 0, "rank_only": 0}
    for _, ai in ITEMS:
        for d in ai["hard_negatives"]:
            kinds[defense(catalog[d], ai["confirmed_scope"])] += 1
    assert all(v > 0 for v in kinds.values()), kinds


def test_rule_codes_cover_all_confirmed_codes(docs):
    catalog, _ = docs
    """규칙으로 막히는 함정이 확정된 오류 코드를 모두 한 번 이상 다룸 (SCOPE_MISMATCH는 필터로 먼저 빠짐)."""
    seen = {rule_code(catalog[d]) for _, ai in ITEMS for d in ai["hard_negatives"] if defense(catalog[d], ai["confirmed_scope"]) == "rule"}
    assert {"WRONG_VERSION", "UNAPPROVED", "RESTRICTED", "DOC_MISSING"} <= seen


def test_no_holdout_query_leak(docs):
    """시나리오 요청문이 Gold Set holdout 질의를 그대로 쓰지 않음 (시험셋 오염 방지)."""
    _, gold = docs
    holdout = [r[1] for r in gold if r[7] == "holdout"]
    for s in SCENARIOS:
        for q in holdout:
            assert q not in s["request_text"]


@pytest.mark.parametrize("s,ai", ITEMS, ids=IDS)
def test_one_department_per_action_item(s, ai):
    """Action Item 1개 = 부서 1개 (제안 P1·P2). 확정된 마스터 데이터의 부서 매핑으로 확인."""
    assert set(ai["evidence_type_codes"]) <= set(EVIDENCE_TYPES)
    codes = ai.get("confirmed_evidence_type_codes", ai["evidence_type_codes"])
    assert set(ai["evidence_type_codes"]) <= set(codes)
    depts = departments_for(codes)
    assert len(depts) == 1 and depts[0][0] == ai["expected_department"]


@pytest.mark.parametrize("s,ai", ITEMS, ids=IDS)
def test_answers_match_requested_evidence_type(docs, s, ai):
    """정답 문서의 증빙 코드(evidence_code_for)가 Action Item이 요청한 코드 안에 있음 — REQ-01과 같은 기준."""
    catalog, _ = docs
    for d in ai["relevant"]:
        row = catalog[d]
        assert evidence_code_for(row["문서유형"], row["문서번호"]) in ai.get("confirmed_evidence_type_codes", ai["evidence_type_codes"]), d


SCOPE_INDEPENDENT = {"UNAPPROVED", "RESTRICTED", "WRONG_VERSION", "DOC_MISSING"}


@pytest.mark.parametrize("s,ai", ITEMS, ids=IDS)
def test_expected_verdicts_match_xlsx(docs, s, ai):
    """expected_verdicts(시나리오별 기대 판정)가 확정 범위와 xlsx로 계산한 값과 같음.

    - search: 범위 필터를 통과하면 included, 아니면 excluded
    - rule: 범위가 달라 빠지는 문서는 SCOPE_MISMATCH, 범위와 무관한 xlsx 코드는 항상 포함.
      범위가 '제한 없음'이라 필터를 통과한 문서의 xlsx SCOPE_MISMATCH는 나오지 않음 (빈 목록 = 통과)
    """
    catalog, _ = docs
    verdicts = ai["expected_verdicts"]
    assert set(verdicts) == set(ai["hard_negatives"])
    for d, v in verdicts.items():
        included = passes_scope(catalog[d], ai["confirmed_scope"])
        code = rule_code(catalog[d])
        rule = ([] if included else ["SCOPE_MISMATCH"]) + ([code] if code in SCOPE_INDEPENDENT else [])
        assert v == {"search": "included" if included else "excluded", "rule": rule}, d
        assert (v["search"], bool(v["rule"])) != ("included", False) or defense(catalog[d], ai["confirmed_scope"]) == "rank_only"
