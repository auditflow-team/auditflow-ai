"""PDF 파서 연결 설정 테스트 (DB 없음)."""

import pytest

from app.api import page_source


@pytest.fixture(autouse=True)
def _clear_cache():
    page_source.configured_page_source.cache_clear()
    yield
    page_source.configured_page_source.cache_clear()


def test_not_configured_reads_document_pages_db(monkeypatch):
    # 2026-11-09 합의: 기본 본문 출처는 DB document_pages (예전에는 None = 미연결)
    monkeypatch.delenv("PARSED_PAGES_DIR", raising=False)
    assert page_source.configured_page_source() is None
    db = object()
    source = page_source.get_page_source(db)
    assert callable(source)


def test_missing_folder_fails_loudly(monkeypatch, tmp_path):
    monkeypatch.setenv("PARSED_PAGES_DIR", str(tmp_path / "없는 폴더"))
    with pytest.raises(RuntimeError, match="PARSED_PAGES_DIR"):
        page_source.get_page_source(object())


def test_configured_folder_connects_parser(monkeypatch, tmp_path):
    monkeypatch.setenv("PARSED_PAGES_DIR", str(tmp_path))
    source = page_source.get_page_source(object())
    assert callable(source) and source.__name__ == "get_document_pages"  # 파서 서비스의 조회 함수
