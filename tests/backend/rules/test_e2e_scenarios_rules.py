"""E2E 평가 시나리오(tests/e2e/scenarios.json, 유수환)와 Rule Engine·Context Checker 판정 대조 (담당: 신예림).

시나리오나 xlsx 라벨, 규칙이 바뀌어 서로 어긋나면 여기서 실패합니다. DB 없이 돕니다.
본문 검사는 실제 PDF 파서(최윤지, ai/pdf_parser)로 합니다 — ai/requirements.txt(pymupdf) 필요, 없으면 건너뛰지 않고 실패.

기준
- 정답 문서 묶음은 함께 제출하면 막히지 않아야 함
- 범위와 무관한 오류(UNAPPROVED·RESTRICTED·WRONG_VERSION·DOC_MISSING)는 어느 시나리오에서든 xlsx 기대 코드가 나와야 함
- SCOPE_MISMATCH는 메인 범위(P-01·L-2507·CHG-2507) 시나리오에서만 확인. xlsx 기대 코드는 메인 범위 기준 값이라,
  범위 칸이 '제한 없음'인 시나리오에서는 규칙상 날 수 없음 (예: S4)
- 근거 없음(expect_empty) 시나리오는 비슷한 문서로 대신 내도 막혀야 함
"""

import json
import sys
import uuid
from dataclasses import replace
from pathlib import Path

import pytest

from app.db.enums import Severity
from app.governance.context_checker import run_context_checks
from app.governance.rule_engine import DocRef, DocumentFacts, validate
from app.governance.evidence import required_scope_fields
from app.master_data import required_codes_for
from scripts.evaluate_rules import SCENARIO_SCOPE
from scripts.seed_documents import build_records, read_metadata

REPO = Path(__file__).resolve().parents[3]
DUMMY = REPO / "backend" / "dummy_data"
SCENARIOS = json.loads((REPO / "tests" / "e2e" / "scenarios.json").read_text(encoding="utf-8"))["scenarios"]
MAIN_SCOPE = {"product_code": "P-01", "lot_code": "L-2507", "change_number": "CHG-2507"}
SCOPE_INDEPENDENT = {"UNAPPROVED", "RESTRICTED", "WRONG_VERSION", "DOC_MISSING"}


@pytest.fixture(scope="module")
def world():
    if str(REPO / "ai") not in sys.path:
        sys.path.insert(0, str(REPO / "ai"))
    from pdf_parser import InMemoryPageStore, PdfPageService

    xlsx = next(DUMMY.glob("*.xlsx"))
    records = {r["doc_key"]: r for r in build_records(xlsx, DUMMY)}
    labels = {
        str(r.values["문서ID"]).strip(): (str(r.values["규칙 검증 기대값"]).strip(), str(r.values.get("기대 오류 코드") or "").strip())
        for r in read_metadata(xlsx)
    }
    registry = {
        r["id"]: DocumentFacts(
            document_id=r["id"], document_number=r["document_number"], version=r["version"], sha256=r["sha256"],
            document_type=r["document_type"], approval_status=r["approval_status"],
            disclosure_class=r["disclosure_class"], effective_from=r["effective_from"],
            effective_to=r["effective_to"], product_code=r["product_code"], lot_code=r["lot_code"],
            change_number=r["change_number"], evidence_type_code=r["evidence_type_code"],
        )  # fmt: skip
        for r in records.values()
    }
    parser = PdfPageService(InMemoryPageStore())
    for r in records.values():
        parser.parse_document(DUMMY / r["file_name"], r["id"], r["version"])
    return records, labels, registry, parser.get_document_pages


def _blocking(world, keys, ai) -> set[str]:
    records, _, registry, pages = world
    refs = [DocRef(records[k]["id"], records[k]["version"], records[k]["sha256"]) for k in keys]
    codes = ai.get("confirmed_evidence_type_codes") or ai["evidence_type_codes"]
    scope = replace(SCENARIO_SCOPE, **ai["confirmed_scope"], **required_scope_fields(required_codes_for(codes)))
    result = validate(uuid.uuid4(), refs, scope, registry, extra_findings=run_context_checks(refs, pages).findings)
    return {f.error_code.value for f in result.findings if f.severity == Severity.BLOCKING}


CASES = [(s["id"], ai) for s in SCENARIOS for ai in s["action_items"]]
IDS = [f'{sid}-{ai["key"]}' for sid, ai in CASES]


@pytest.mark.parametrize(("sid", "ai"), CASES, ids=IDS)
def test_relevant_documents_pass_together(world, sid, ai):
    if ai.get("expect_empty"):
        assert ai["relevant"] == [], f"{sid}: 근거 없음 시나리오에 정답 문서가 있음"
        return
    assert _blocking(world, ai["relevant"], ai) == set(), f"{sid}: 정답 묶음 {ai['relevant']}이 막힘"


@pytest.mark.parametrize(("sid", "ai"), CASES, ids=IDS)
def test_trap_documents_get_expected_code(world, sid, ai):
    _, labels, _, _ = world
    main_scope = ai["confirmed_scope"] == MAIN_SCOPE
    for key in ai["hard_negatives"]:
        label, expected = labels[key]
        if label != "FAIL":
            continue  # 라벨 PASS인 hard negative는 검색 평가용 (규칙상 통과 가능)
        if expected in SCOPE_INDEPENDENT or (expected == "SCOPE_MISMATCH" and main_scope):
            got = _blocking(world, [key], ai)
            assert expected in got, f"{sid}/{key}: 기대 {expected}, 판정 {sorted(got) or '통과'}"


def test_scope_mismatch_cannot_fire_when_scope_is_unrestricted(world):
    # S4: 범위 3칸 모두 '제한 없음' → 다른 Lot·제품 Deviation도 규칙상 통과 (검색 순위로만 측정하는 시나리오)
    [ai] = [a for s in SCENARIOS if s["id"] == "S4" for a in s["action_items"]]
    assert ai["confirmed_scope"] == {"product_code": None, "lot_code": None, "change_number": None}
    for key in ("DOC-076", "DOC-089", "DOC-090"):
        assert "SCOPE_MISMATCH" not in _blocking(world, [key], ai)


def test_no_evidence_scenario_blocks_substitutes(world):
    # 근거 없음: 범위에 맞는 문서가 없으면 비슷한 문서를 대신 내도 막혀야 함
    for sid, ai in CASES:
        if ai.get("expect_empty"):
            for key in ai["hard_negatives"] + ai.get("related_ok", []):
                assert _blocking(world, [key], ai), f"{sid}/{key}: 대신 낸 문서가 통과함"
