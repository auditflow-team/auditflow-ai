"""PDF 파서 연결 설정 테스트 (DB 없음)."""

import pytest

from app.api import page_source


@pytest.fixture(autouse=True)
def _clear_cache():
    page_source.configured_page_source.cache_clear()
    yield
    page_source.configured_page_source.cache_clear()


def test_not_configured_means_not_connected(monkeypatch):
    monkeypatch.delenv("PARSED_PAGES_DIR", raising=False)
    assert page_source.get_page_source() is None


def test_missing_folder_fails_loudly(monkeypatch, tmp_path):
    monkeypatch.setenv("PARSED_PAGES_DIR", str(tmp_path / "없는 폴더"))
    with pytest.raises(RuntimeError, match="PARSED_PAGES_DIR"):
        page_source.get_page_source()


def test_configured_folder_connects_parser(monkeypatch, tmp_path):
    monkeypatch.setenv("PARSED_PAGES_DIR", str(tmp_path))
    source = page_source.get_page_source()
    assert callable(source) and source.__name__ == "get_document_pages"  # 파서 서비스의 조회 함수
