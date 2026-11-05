"""PyMuPDF로 PDF를 페이지별 원문 텍스트로 바꿉니다.

- 요약·LLM 가공을 하지 않습니다. 추출한 텍스트를 그대로 돌려줍니다.
- `sort=True`로 위→아래, 왼쪽→오른쪽 순서로 읽습니다. 표는 한 행이 한 줄에 남고, 셀 안 텍스트도 포함됩니다.
- 해시와 텍스트를 같은 바이트에서 만듭니다. 읽는 사이에 파일이 바뀌어도 둘이 어긋나지 않습니다.
"""

from __future__ import annotations

import hashlib

import pymupdf

from pdf_parser.errors import PdfParseError

# 추출 방식이 바뀌면 끝 번호를 올립니다. (contracts §5-F parser_version)
PARSER_VERSION = f"pymupdf{pymupdf.VersionBind}-mupdf{pymupdf.VersionFitz}-v1"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def extract_page_texts(data: bytes) -> list[str]:
    """PDF 바이트 → 페이지 순서대로 텍스트 목록 (index 0 = 1쪽). 빈 페이지는 빈 문자열."""
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            return [page.get_text("text", sort=True) for page in doc]
    except Exception as exc:  # 손상·암호화 등 PyMuPDF 오류 종류가 많아 한곳에서 감쌈
        raise PdfParseError(f"PDF를 읽지 못했습니다: {type(exc).__name__}: {exc}") from exc
