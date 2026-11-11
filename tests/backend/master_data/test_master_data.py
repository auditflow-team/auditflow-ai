"""마스터 데이터(증빙 코드·부서 매핑) 테스트 — 담당: 유수환."""

from collections import Counter
from pathlib import Path

import pytest
from openpyxl import load_workbook

from app import master_data as md

DUMMY_DIR = Path(__file__).resolve().parents[3] / "backend" / "dummy_data"
METADATA_XLSX = next(DUMMY_DIR.glob("*.xlsx"), None)


def _dummy_documents() -> list[dict]:
    """xlsx 문서목록 시트 → 행 dict 목록 (헤더 행은 '문서유형'이 있는 행)."""
    rows = list(load_workbook(METADATA_XLSX, read_only=True, data_only=True)["문서목록"].iter_rows(values_only=True))
    header_at = next(i for i, r in enumerate(rows) if "문서유형" in r)
    header = rows[header_at]
    return [dict(zip(header, r)) for r in rows[header_at + 1 :] if r[0]]


def test_evidence_codes_are_12_and_all_mapped_to_known_departments():
    assert len(md.EVIDENCE_TYPES) == 12
    assert set(md.DEPARTMENT_RULES) == set(md.EVIDENCE_TYPES)
    assert set(md.DEPARTMENT_RULES.values()) <= set(md.DEPARTMENTS)
    assert set(md.DOCUMENT_TYPE_TO_CODE.values()) <= set(md.EVIDENCE_TYPES)
    assert {code for _, _, code in md.OTHER_TYPE_NUMBER_RULES} <= set(md.EVIDENCE_TYPES)


@pytest.mark.parametrize(
    ("document_type", "document_number", "expected"),
    [
        ("Validation", "VR-0412", "VALIDATION"),
        ("변경관리", "CHG-2507", "CHANGE_CONTROL"),
        ("기타", "RM-17-COA-2507", "COA"),
        ("기타", "TRN-CHG-2507", "TRAINING"),
        ("기타", "EQ-VAL-041", "CALIBRATION"),
        ("기타", "SAMPLE-2507", "STABILITY"),
        ("기타", "EMAIL-2507", "OTHER"),
        ("기타", "RECON-2507", "OTHER"),
        ("기타", None, "OTHER"),
        ("모르는 유형", "X-1", "OTHER"),
        (None, None, "OTHER"),
        # 문서번호 규칙은 "기타"에만 적용
        ("Validation", "EQ-VAL-041", "VALIDATION"),
    ],
)
def test_evidence_code_for(document_type, document_number, expected):
    assert md.evidence_code_for(document_type, document_number) == expected


def test_departments_for():
    assert md.departments_for(["VALIDATION"]) == [("VALIDATION", "DEPT-VALIDATION")]
    # 같은 부서는 한 번만, 처음 나온 규칙 ID
    assert md.departments_for(["VALIDATION", "STABILITY"]) == [("VALIDATION", "DEPT-VALIDATION")]
    assert md.departments_for(["VALIDATION", "DEVIATION"]) == [
        ("VALIDATION", "DEPT-VALIDATION"),
        ("QA", "DEPT-DEVIATION"),
    ]
    # fallback: 매핑에 없는 코드, 빈 목록
    assert md.departments_for(["UNKNOWN"]) == [("QA", "DEPT-FALLBACK-QA")]
    assert md.departments_for([]) == [("QA", "DEPT-FALLBACK-QA")]


@pytest.mark.skipif(METADATA_XLSX is None, reason="합성 문서 xlsx 없음")
def test_all_109_dummy_documents_get_expected_codes():
    codes = {d["문서ID"]: md.evidence_code_for(d["문서유형"], d["문서번호"]) for d in _dummy_documents()}
    assert len(codes) == 109
    assert Counter(codes.values()) == {
        "SOP": 20, "VALIDATION": 20, "DEVIATION": 17, "STABILITY": 16, "CHANGE_CONTROL": 15,
        "CAPA": 6, "MBR": 5, "OTHER": 3, "QI": 3, "COA": 2, "TRAINING": 1, "CALIBRATION": 1,
    }
    # "기타" 8건 대응 (2026-11-05 확정)
    assert {k: codes[k] for k in ("DOC-093", "DOC-094", "DOC-095", "DOC-096", "DOC-097", "DOC-098", "DOC-099", "DOC-100")} == {
        "DOC-093": "TRAINING", "DOC-094": "COA", "DOC-095": "COA", "DOC-096": "CALIBRATION",
        "DOC-097": "STABILITY", "DOC-098": "OTHER", "DOC-099": "OTHER", "DOC-100": "OTHER",
    }


# ── Required Evidence Matrix (형식: 신예림과 합의 2026-11-05) ─────────


def test_matrix_v1_each_code_requires_itself_and_excludes_other():
    assert isinstance(md.MATRIX_VERSION, str) and md.MATRIX_VERSION
    assert set(md.REQUIRED_EVIDENCE) == set(md.EVIDENCE_TYPES) - {"OTHER"}
    for code, required in md.REQUIRED_EVIDENCE.items():
        assert code in required  # 요청 코드 자신 포함
        assert set(required) <= set(md.EVIDENCE_TYPES) - {"OTHER"}  # OTHER는 필수를 채울 수 없음


RE = md.RequiredEvidence


@pytest.mark.parametrize(
    ("requested", "expected"),
    [
        (["VALIDATION"], RE(("VALIDATION",))),
        # 정렬·중복 제거
        (["STABILITY", "DEVIATION", "VALIDATION"], RE(("DEVIATION", "STABILITY", "VALIDATION"))),
        (["CAPA", "CAPA"], RE(("CAPA",))),
        (("COA",), RE(("COA",))),
        # 요청 코드 없음 → None (REQ-02)
        ([], None),
        # 판단할 수 없는 코드만 → 필수는 비고 undetermined에 (REQ-02 WARNING, 통과 아님)
        (["OTHER"], RE((), ("OTHER",))),
        (["UNKNOWN"], RE((), ("UNKNOWN",))),
        # 섞이면 아는 코드는 정상 검사, 모르는 부분만 undetermined (2026-11-11 빈틈 수정)
        (["CAPA", "OTHER"], RE(("CAPA",), ("OTHER",))),
        (["VALIDATION", "OTHER", "UNKNOWN", "OTHER"], RE(("VALIDATION",), ("OTHER", "UNKNOWN"))),
    ],
)
def test_required_codes_for(requested, expected):
    assert md.required_codes_for(requested) == expected


def test_mixed_other_no_longer_hides_known_requirement():
    """[CAPA, OTHER]에서 OTHER 때문에 CAPA 필수 검사가 사라지면 안 됨 (예전 동작: 전체 None)."""
    result = md.required_codes_for(["CAPA", "OTHER"])
    assert result is not None and "CAPA" in result.codes
