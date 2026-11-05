"""PDF 파서 테스트 공통 설정.

ai/ (파서)와 backend/ (Context Checker 연결 확인용)를 import 경로에 넣습니다.
실행: 저장소 루트에서 `python -m pytest ai/tests`
"""

import ast
import sys
import uuid
from pathlib import Path

import pymupdf
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
for path in (REPO_ROOT / "ai", REPO_ROOT / "backend"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

DUMMY_DIR = REPO_ROOT / "backend" / "dummy_data"


def make_pdf(path: Path, pages: list[str]) -> Path:
    """페이지마다 주어진 ASCII 텍스트를 줄 단위로 적은 PDF를 만듭니다. 빈 문자열이면 빈 페이지."""
    with pymupdf.open() as doc:
        for text in pages:
            page = doc.new_page()
            for i, line in enumerate(text.splitlines()):
                page.insert_text((72, 72 + 16 * i), line)
        doc.save(path)
    return path


def _seed_namespace() -> uuid.UUID:
    """seed(backend/scripts/seed_documents.py)와 같은 문서 ID를 쓰려고 그 상수를 소스에서 읽습니다."""
    tree = ast.parse((REPO_ROOT / "backend" / "scripts" / "seed_documents.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "DOCUMENT_ID_NAMESPACE" for t in node.targets):
            return uuid.UUID(node.value.args[0].value)
    raise AssertionError("seed_documents.py에서 DOCUMENT_ID_NAMESPACE를 찾지 못했습니다")


@pytest.fixture(scope="session")
def dummy_documents() -> dict[str, tuple[uuid.UUID, str, Path]]:
    """더미 PDF 109건: doc_key → (seed와 같은 document_id, xlsx 버전, 파일 경로)."""
    from openpyxl import load_workbook

    namespace = _seed_namespace()
    xlsx = next(DUMMY_DIR.glob("*.xlsx"))
    ws = load_workbook(xlsx, read_only=True, data_only=True)["문서목록"]
    header, versions = None, {}
    for row in ws.iter_rows(values_only=True):
        if header is None:
            if row and row[0] == "문서ID":
                header = list(row)
            continue
        if row and row[0]:
            versions[row[0]] = row[header.index("버전")]
    files = {p.name.split("_", 1)[0]: p for p in DUMMY_DIR.glob("DOC-*.pdf")}
    assert set(files) == set(versions), "PDF 파일과 xlsx 문서목록의 문서ID가 다릅니다"
    return {key: (uuid.uuid5(namespace, key), versions[key], files[key]) for key in sorted(files)}
