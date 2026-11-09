"""증빙 제출의 본문 출처(Context Checker page_source) — 공용 (처음 추가: 신예림).

기본: DB `document_pages` (app.governance.document_pages, 2026-11-09 최윤지·신예림 합의로 전환).
  그 문서 버전의 페이지가 저장돼 있지 않으면 본문 검사가 '본문을 받지 못함'(POTENTIAL_GAP)으로 남깁니다.
[임시] PARSED_PAGES_DIR 환경변수가 있으면 그 폴더에 미리 파싱해 둔 결과(JsonDirPageStore)를 대신 읽습니다.

[임시] ai/ 패키지를 import 경로에 넣는 방식은 패키지 설치 방식이 정해지면 바꿉니다 (ADR-010 영향 항목).
파서를 쓰려면 ai/requirements.txt(pymupdf)도 설치해야 합니다.
"""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

from fastapi import Depends
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.governance.context_checker import PageSource
from app.governance.document_pages import db_page_source

AI_DIR = Path(__file__).resolve().parents[3] / "ai"


@lru_cache
def configured_page_source() -> PageSource | None:
    root = os.environ.get("PARSED_PAGES_DIR")
    if not root:
        return None
    if not Path(root).is_dir():
        raise RuntimeError(f"PARSED_PAGES_DIR 폴더가 없습니다: {root}")
    if str(AI_DIR) not in sys.path:
        sys.path.insert(0, str(AI_DIR))
    try:
        from pdf_parser import JsonDirPageStore, PdfPageService
    except ImportError as exc:  # pymupdf 미설치 등 — 조용히 미연결로 두지 않고 알림
        raise RuntimeError(f"PDF 파서를 불러오지 못했습니다 (ai/requirements.txt 설치 확인): {exc}") from exc
    return PdfPageService(JsonDirPageStore(root)).get_document_pages


def get_page_source(db: Session = Depends(get_db)) -> PageSource | None:
    """FastAPI 의존성. PARSED_PAGES_DIR(임시)가 있으면 그 폴더, 없으면 같은 요청의 DB 세션으로 document_pages를 읽습니다.

    테스트에서는 app.dependency_overrides로 바꿉니다.
    """
    return configured_page_source() or db_page_source(db)
