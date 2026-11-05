"""문서 메타데이터 엑셀(더미 109건)을 documents 테이블에 넣습니다. (담당: 신예림)

사용법 (backend/ 폴더에서):
    DATABASE_URL=... python -m scripts.seed_documents \
        --metadata "dummy_data/AuditFlow_AI_문서더미_109건.xlsx" \
        --files dummy_data

- 같은 엑셀로 여러 번 실행해도 결과가 같습니다 (doc_key 기준 upsert, 문서 ID는 doc_key에서 결정).
- 모르는 값(승인상태·공개 구분)이 나오면 추측하지 않고 오류로 멈춥니다 (fail-closed).
- 평가용 정답 라벨 열은 DB에 넣지 않습니다. 평가 코드가 엑셀에서 직접 읽습니다.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.db.enums import DisclosureClass, DocumentApprovalStatus
from app.db.models import Document
from app.db.session import get_engine
from app.master_data import evidence_code_for

SHEET_NAME = "문서목록"
HEADER_FIRST_CELL = "문서ID"

# doc_key → 문서 ID를 항상 같게 만들기 위한 고정 네임스페이스 (값 자체는 임의로 정한 상수)
DOCUMENT_ID_NAMESPACE = uuid.UUID("5b0f7c2e-8f3a-4d1e-9c4b-2a6e1f0d3b71")

# 원문 → 코드 매핑 (PROPOSED, docs/db-schema.md 참고)
APPROVAL_STATUS_MAP = {
    "승인": DocumentApprovalStatus.APPROVED,
    # 더미 데이터 README §6 제안 수용 (2026-11-05, 신예림): 발효 상태로 봄
    "합성 예시": DocumentApprovalStatus.APPROVED,  # MBR 실행 기록
    "개선 계획": DocumentApprovalStatus.APPROVED,  # QI 계획 문서
    "검토중": DocumentApprovalStatus.IN_REVIEW,
    "초안": DocumentApprovalStatus.DRAFT,
    "미승인": DocumentApprovalStatus.UNAPPROVED,
}
DISCLOSURE_MAP = {
    "내부·감사 공개 가능": DisclosureClass.AUDIT_DISCLOSABLE,
    "제한 공개": DisclosureClass.RESTRICTED,
    "내부 참고 전용": DisclosureClass.INTERNAL_ONLY,
}
# 특정 제품·Lot·변경에 한정되지 않음을 뜻하는 원문 → NULL
NOT_SCOPED_VALUES = {"공통", "해당 없음", ""}

# 해시를 계산할 문서 파일 형식
DOCUMENT_FILE_SUFFIXES = frozenset({".docx", ".pdf"})

# DB에 넣는 열 (나머지 정답 라벨 열은 넣지 않음)
DOCUMENT_COLUMNS = [
    "문서ID", "문서번호", "문서명", "문서유형", "버전", "승인상태", "효력 시작일", "효력 종료일",
    "제품ID", "Lot ID", "변경번호", "담당부서", "담당 역할", "공개 구분",
]  # fmt: skip
LABEL_COLUMNS = [
    "시나리오 관계", "연결 Action Item", "정답셋 구분", "규칙 검증 기대값", "의도된 오류 유형",
    "기대 오류 코드",
]  # fmt: skip


class SeedError(ValueError):
    pass


@dataclass
class MetadataRow:
    values: dict[str, object]
    excel_row: int


def read_metadata(path: Path) -> list[MetadataRow]:
    wb = load_workbook(path, read_only=True, data_only=True)
    if SHEET_NAME not in wb.sheetnames:
        raise SeedError(f"'{SHEET_NAME}' 시트가 없습니다: {wb.sheetnames}")
    ws = wb[SHEET_NAME]

    header: list[str] | None = None
    rows: list[MetadataRow] = []
    for idx, raw in enumerate(ws.iter_rows(values_only=True), start=1):
        if header is None:
            # 제목·설명 줄이 위에 있어서, 첫 칸이 '문서ID'인 줄을 헤더로 찾음
            if raw and raw[0] == HEADER_FIRST_CELL:
                header = [str(c).strip() if c is not None else "" for c in raw]
                missing = [c for c in DOCUMENT_COLUMNS if c not in header]
                if missing:
                    raise SeedError(f"헤더에 필요한 열이 없습니다: {missing}")
            continue
        if not raw or raw[0] is None:
            continue
        rows.append(MetadataRow(dict(zip(header, raw)), idx))
    if header is None:
        raise SeedError(f"'{HEADER_FIRST_CELL}'로 시작하는 헤더 줄을 찾지 못했습니다")
    return rows


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _scoped(value: object) -> str | None:
    text = _text(value)
    return None if text in NOT_SCOPED_VALUES else text


def _date(value: object, row: MetadataRow, column: str) -> date | None:
    if value is None or _text(value) == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(_text(value))
    except ValueError as exc:
        raise SeedError(f"{row.excel_row}행 '{column}' 날짜 형식 오류: {value!r}") from exc


def _mapped(mapping: dict, value: object, row: MetadataRow, column: str) -> str:
    text = _text(value)
    if text not in mapping:
        raise SeedError(
            f"{row.excel_row}행 '{column}' 값 '{text}'의 매핑이 없습니다. "
            f"허용 값: {list(mapping)}. 새 값이면 매핑 표(PROPOSED)를 먼저 합의하세요."
        )
    return mapping[text].value


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_files(files_dir: Path | None) -> dict[str, Path]:
    """파일명이 'DOC-001_...' 형식인 문서 파일(DOCUMENT_FILE_SUFFIXES)을 doc_key로 묶음."""
    if files_dir is None:
        return {}
    found: dict[str, Path] = {}
    for path in sorted(files_dir.iterdir()):
        if path.suffix.lower() not in DOCUMENT_FILE_SUFFIXES:
            continue
        key = path.name.split("_", 1)[0]
        if key in found:
            raise SeedError(f"같은 문서 키의 파일이 둘 이상입니다: {found[key].name}, {path.name}")
        found[key] = path
    return found


def to_document_record(row: MetadataRow, files: dict[str, Path]) -> dict:
    v = row.values
    doc_key = _text(v["문서ID"])
    if not doc_key:
        raise SeedError(f"{row.excel_row}행 문서ID가 비어 있습니다")
    file_path = files.get(doc_key)
    return {
        "id": uuid.uuid5(DOCUMENT_ID_NAMESPACE, doc_key),
        "doc_key": doc_key,
        "document_number": _text(v["문서번호"]),
        "version": _text(v["버전"]),
        "sha256": sha256_of(file_path) if file_path else None,
        "file_name": file_path.name if file_path else None,
        "title": _text(v["문서명"]),
        "document_type": _text(v["문서유형"]),
        # 증빙 유형 코드: 마스터 데이터(유수환)의 변환 규칙을 그대로 씀 (규칙을 여기서 다시 구현하지 않음)
        "evidence_type_code": evidence_code_for(_text(v["문서유형"]), _text(v["문서번호"])),
        "approval_status": _mapped(APPROVAL_STATUS_MAP, v["승인상태"], row, "승인상태"),
        "effective_from": _date(v["효력 시작일"], row, "효력 시작일"),
        "effective_to": _date(v["효력 종료일"], row, "효력 종료일"),
        "product_code": _scoped(v["제품ID"]),
        "lot_code": _scoped(v["Lot ID"]),
        "change_number": _scoped(v["변경번호"]),
        "owner_department": _text(v["담당부서"]),
        "owner_role": _text(v["담당 역할"]) or None,
        "disclosure_class": _mapped(DISCLOSURE_MAP, v["공개 구분"], row, "공개 구분"),
        "raw_metadata": {
            col: (v[col].date().isoformat() if isinstance(v[col], datetime) else v[col])
            for col in DOCUMENT_COLUMNS
        },
    }


def build_records(metadata: Path, files_dir: Path | None) -> list[dict]:
    rows = read_metadata(metadata)
    files = find_files(files_dir)
    records = [to_document_record(row, files) for row in rows]
    keys = [r["doc_key"] for r in records]
    duplicates = {k for k in keys if keys.count(k) > 1}
    if duplicates:
        raise SeedError(f"문서ID가 중복됩니다: {sorted(duplicates)}")
    unknown_files = set(files) - set(keys)
    if unknown_files:
        raise SeedError(f"메타데이터에 없는 파일이 있습니다: {sorted(unknown_files)}")
    return records


def upsert_documents(records: list[dict]) -> int:
    stmt = insert(Document).values(records)
    update_cols = {c: stmt.excluded[c] for c in records[0] if c not in ("id", "doc_key")}
    update_cols["updated_at"] = stmt.excluded.updated_at  # server default now()
    stmt = stmt.on_conflict_do_update(index_elements=[Document.doc_key], set_=update_cols)
    with get_engine().begin() as conn:
        conn.execute(stmt)
        return conn.execute(select(func.count()).select_from(Document)).scalar_one()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--metadata", type=Path, required=True, help="문서 메타데이터 엑셀 경로")
    parser.add_argument("--files", type=Path, help="문서 파일(DOC-xxx_*.docx) 폴더. 해시 계산용")
    args = parser.parse_args(argv)

    try:
        records = build_records(args.metadata, args.files)
    except SeedError as exc:
        print(f"[seed 실패] {exc}", file=sys.stderr)
        return 1
    total = upsert_documents(records)
    with_file = sum(1 for r in records if r["sha256"])
    print(f"[seed 완료] 메타데이터 {len(records)}건 반영 (파일 해시 {with_file}건), documents 테이블 총 {total}건")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
