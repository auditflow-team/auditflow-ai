"""문서 메타데이터 시드 테스트."""

from pathlib import Path

import pytest
from openpyxl import Workbook

from sqlalchemy import text

from scripts import seed_documents as seed

REPO_ROOT = Path(__file__).resolve().parents[3]
DUMMY_DIR = REPO_ROOT / "backend" / "dummy_data"
METADATA_XLSX = next(DUMMY_DIR.glob("*.xlsx"), None)

HEADER = seed.DOCUMENT_COLUMNS + seed.LABEL_COLUMNS + ["데이터 출처"]


def _row(**overrides):
    base = {
        "문서ID": "DOC-900", "문서번호": "VR-0001", "문서명": "테스트 Validation Report",
        "문서유형": "Validation", "버전": "v1.0", "승인상태": "승인", "효력 시작일": "2025-08-01",
        "효력 종료일": None, "제품ID": "P-01", "Lot ID": "L-2507", "변경번호": "CHG-2507",
        "담당부서": "Validation", "담당 역할": "Validation 담당자", "공개 구분": "내부·감사 공개 가능",
        "시나리오 관계": "정답 증빙", "연결 Action Item": "AI-01", "정답셋 구분": "정답 후보",
        "규칙 검증 기대값": "PASS", "의도된 오류 유형": "없음", "데이터 출처": "SIMULATION",
        "기대 오류 코드": "-",
    }  # fmt: skip
    base.update(overrides)
    return [base[h] for h in HEADER]


def _write_xlsx(path: Path, rows: list[list]) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = seed.SHEET_NAME
    ws.append(["제목 줄 (헤더 위의 설명)"])
    ws.append([])
    ws.append(HEADER)
    for r in rows:
        ws.append(r)
    wb.save(path)
    return path


# ---------- DB 없이 도는 단위 테스트 ----------


def test_maps_korean_values_and_hides_answer_labels(tmp_path):
    xlsx = _write_xlsx(tmp_path / "m.xlsx", [_row()])
    [record] = seed.build_records(xlsx, None)
    assert record["approval_status"] == "APPROVED"
    assert record["disclosure_class"] == "AUDIT_DISCLOSABLE"
    assert record["sha256"] is None  # 파일이 없으면 해시 없음
    # 정답 라벨은 DB 레코드 어디에도 들어가지 않아야 함
    for label in seed.LABEL_COLUMNS:
        assert label not in record
        assert label not in record["raw_metadata"]


def test_evidence_type_code_comes_from_master_data(tmp_path):
    from app.master_data import evidence_code_for

    rows = [
        _row(),  # Validation
        _row(**{"문서ID": "DOC-901", "문서번호": "RM-17-COA-2507", "문서유형": "기타"}),
        _row(**{"문서ID": "DOC-902", "문서번호": "UNKNOWN-1", "문서유형": "없는 유형"}),
    ]
    records = seed.build_records(_write_xlsx(tmp_path / "m.xlsx", rows), None)
    assert [r["evidence_type_code"] for r in records] == ["VALIDATION", "COA", "OTHER"]
    for r in records:  # 시드가 규칙을 따로 구현하지 않고 마스터 데이터 결과와 같아야 함
        assert r["evidence_type_code"] == evidence_code_for(r["document_type"], r["document_number"])


def test_common_and_not_applicable_become_null(tmp_path):
    xlsx = _write_xlsx(
        tmp_path / "m.xlsx", [_row(**{"제품ID": "공통", "Lot ID": "해당 없음", "변경번호": "해당 없음"})]
    )
    [record] = seed.build_records(xlsx, None)
    assert record["product_code"] is None
    assert record["lot_code"] is None
    assert record["change_number"] is None


@pytest.mark.parametrize("raw", ["합성 예시", "개선 계획"])
def test_synthetic_example_and_improvement_plan_are_in_force(tmp_path, raw):
    # 더미 데이터 README §6 제안 수용: MBR 실행 기록·QI 계획 문서는 발효로 봄
    xlsx = _write_xlsx(tmp_path / "m.xlsx", [_row(**{"승인상태": raw})])
    [record] = seed.build_records(xlsx, None)
    assert record["approval_status"] == "APPROVED"


def test_unknown_value_stops_instead_of_guessing(tmp_path):
    xlsx = _write_xlsx(tmp_path / "m.xlsx", [_row(**{"승인상태": "반려"})])
    with pytest.raises(seed.SeedError, match="반려"):
        seed.build_records(xlsx, None)


def test_duplicate_doc_key_is_rejected(tmp_path):
    xlsx = _write_xlsx(tmp_path / "m.xlsx", [_row(), _row(**{"문서번호": "VR-0002"})])
    with pytest.raises(seed.SeedError, match="중복"):
        seed.build_records(xlsx, None)


def test_document_id_is_stable_and_file_hash_is_computed(tmp_path):
    files = tmp_path / "files"
    files.mkdir()
    (files / "DOC-900_VR-0001_v1.0.docx").write_bytes(b"synthetic file")
    xlsx = _write_xlsx(tmp_path / "m.xlsx", [_row()])
    first = seed.build_records(xlsx, files)[0]
    second = seed.build_records(xlsx, files)[0]
    assert first["id"] == second["id"]
    assert first["sha256"] == seed.sha256_of(files / "DOC-900_VR-0001_v1.0.docx")
    assert len(first["sha256"]) == 64


def test_file_without_metadata_is_rejected(tmp_path):
    files = tmp_path / "files"
    files.mkdir()
    (files / "DOC-999_UNKNOWN_v1.0.docx").write_bytes(b"x")
    xlsx = _write_xlsx(tmp_path / "m.xlsx", [_row()])
    with pytest.raises(seed.SeedError, match="DOC-999"):
        seed.build_records(xlsx, files)


# ---------- 실제 더미 데이터 + DB 통합 테스트 ----------


def scalar_count(engine, sql: str) -> int:
    with engine.connect() as conn:
        return conn.execute(text(sql)).scalar_one()


def test_real_dummy_metadata_seeds_twice_with_same_result(migrated_db):
    assert METADATA_XLSX is not None, "backend/dummy_data에 메타데이터 엑셀이 없습니다 (경로가 바뀌었으면 테스트도 고쳐 주세요)"
    assert seed.main(["--metadata", str(METADATA_XLSX), "--files", str(DUMMY_DIR)]) == 0
    first_ids = scalar_count(migrated_db, "SELECT count(*) FROM documents")
    assert seed.main(["--metadata", str(METADATA_XLSX), "--files", str(DUMMY_DIR)]) == 0
    assert scalar_count(migrated_db, "SELECT count(*) FROM documents") == first_ids == 109
    hashed = scalar_count(migrated_db, "SELECT count(*) FROM documents WHERE sha256 IS NOT NULL")
    # 파일 형식이 바뀌어도(docx → pdf) 시드가 지원하는 형식 전체를 셈
    file_count = sum(
        1 for p in DUMMY_DIR.glob("DOC-*") if p.suffix.lower() in seed.DOCUMENT_FILE_SUFFIXES
    )
    assert file_count > 0, "backend/dummy_data에 문서 파일이 없습니다"
    assert hashed == file_count
    # 109건 모두 증빙 유형 코드가 채워져야 함 (마스터 데이터 12개 중 하나)
    from app.master_data import EVIDENCE_TYPES

    with migrated_db.connect() as conn:
        codes = [row[0] for row in conn.execute(text("SELECT evidence_type_code FROM documents"))]
    assert len(codes) == 109 and None not in codes
    assert set(codes) <= set(EVIDENCE_TYPES)
