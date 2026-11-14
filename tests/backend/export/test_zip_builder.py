"""ZIP 구성 (contracts §7-10, 2026-11-10 합의) — 순수 함수 테스트. DB 없이 돌아갑니다."""

import csv
import io
import zipfile
from datetime import UTC, datetime

from app.export.zip_builder import (
    SIMULATION_MARK,
    ExportDocument,
    ExportMeta,
    ItemFolder,
    build_zip,
    folder_name,
    safe_component,
    zip_file_name,
)

NOW = datetime(2026, 11, 10, 6, 30, tzinfo=UTC)  # 15:30 KST
META = ExportMeta("AUD-2026-01", "FDA Mock Audit", NOW, "head-1", "QA_HEAD", NOW)
A01 = ItemFolder("11111111-1111-1111-1111-111111111111", "A-01", "Validation Report")
B02 = ItemFolder("22222222-2222-2222-2222-222222222222", "B-02", "Stability Test")


def doc(key: str, items=(), file_name="vr.pdf", content=b"%PDF-1.4 x") -> ExportDocument:
    return ExportDocument(f"doc-{key}", "v1.0", "a" * 64, key, f"NO-{key}", f"제목 {key}", file_name, content, tuple(items))


def _open(data: bytes) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(data))


def test_folders_by_action_item_and_unlinked_go_to_etc_not_dropped():
    data, placements = build_zip(META, [doc("D1", [A01, B02]), doc("D2", [A01], file_name="stb.pdf"), doc("D3", [])])
    names = _open(data).namelist()
    assert names[:2] == ["README.txt", "manifest.csv"]
    assert sorted(names[2:]) == [
        "A-01_Validation Report/stb.pdf",
        "A-01_Validation Report/vr.pdf",
        "B-02_Stability Test/vr.pdf",  # 여러 건에 제출된 문서는 각 폴더에 모두
        "기타/vr.pdf",  # 제출 연결이 없어도 Gate가 허용했으면 넣음
    ]
    assert len(placements) == 4


def test_manifest_has_one_row_per_file_with_docref():
    data, _ = build_zip(META, [doc("D1", [A01, B02]), doc("D3", [])])
    text = _open(data).read("manifest.csv").decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert [(r["path"], r["display_no"], r["doc_key"], r["version"]) for r in rows] == [
        ("A-01_Validation Report/vr.pdf", "A-01", "D1", "v1.0"),
        ("B-02_Stability Test/vr.pdf", "B-02", "D1", "v1.0"),
        ("기타/vr.pdf", "", "D3", "v1.0"),
    ]
    assert rows[0]["sha256"] == "a" * 64 and rows[0]["action_item_id"] == A01.action_item_id
    assert {r["source"] for r in rows} == {"문서관리"}


def test_manifest_marks_uploaded_documents():
    """담당자 업로드 문서(UPL-)는 출처 '업로드 문서' (2026-11-14)."""
    data, _ = build_zip(META, [doc("UPL-0123456789abcdef", [A01], file_name="uploads/x.pdf")])
    [row] = csv.DictReader(io.StringIO(_open(data).read("manifest.csv").decode("utf-8-sig")))
    assert row["source"] == "업로드 문서"


def test_readme_marks_simulation_and_who_when():
    data, _ = build_zip(META, [doc("D1", [A01])])
    readme = _open(data).read("README.txt").decode("utf-8")
    assert SIMULATION_MARK in readme
    assert "AUD-2026-01" in readme and "head-1 (QA_HEAD)" in readme and "2026-11-10 15:30:00 KST" in readme
    assert "포함 문서: 1건 (파일 1개)" in readme


def test_file_bytes_are_exactly_what_was_verified():
    data, _ = build_zip(META, [doc("D1", [A01], content=b"%PDF verified bytes")])
    assert _open(data).read("A-01_Validation Report/vr.pdf") == b"%PDF verified bytes"


def test_same_file_name_in_one_folder_gets_doc_key_prefix():
    data, _ = build_zip(META, [doc("D1", [A01]), doc("D2", [A01])])
    assert sorted(_open(data).namelist()[2:]) == ["A-01_Validation Report/D2_vr.pdf", "A-01_Validation Report/vr.pdf"]


def test_path_traversal_and_control_chars_are_removed():
    evil = ItemFolder("33333333-3333-3333-3333-333333333333", None, "../../etc/passwd\x00\n" + "가" * 100)
    name = folder_name(evil)
    assert name.startswith("ITEM-33333333_")  # 번호 없는 예전 행 → 대체 이름
    assert "/" not in name and ".." not in name and "\x00" not in name and "\n" not in name
    assert len(name.split("_", 1)[1]) <= 40
    data, _ = build_zip(META, [doc("D1", [evil], file_name="../../secret.pdf")])
    for n in _open(data).namelist():
        assert not n.startswith("/") and ".." not in n and n.count("/") <= 1
    assert safe_component("  ..  ", 10, "fallback") == "fallback"
    assert safe_component('a:b*c?"d<e>f|g\\h', 40, "x") == "a b c d e f g h"


def test_zip_name_is_ascii_and_kst():
    assert zip_file_name("AUD-2026-01", NOW) == "AuditFlow_AUD-2026-01_20261110-1530KST.zip"
    assert zip_file_name("감사 세션", NOW) == "AuditFlow_session_20261110-1530KST.zip"


def test_same_input_same_bytes():
    docs = [doc("D1", [A01])]
    assert build_zip(META, docs)[0] == build_zip(META, docs)[0]
