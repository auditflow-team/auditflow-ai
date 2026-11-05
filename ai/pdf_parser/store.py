"""파싱 결과 저장소 (임시).

contracts §5-F의 최종 저장소는 DB `document_pages`이며 마이그레이션은 신예림 담당입니다.
그 전까지 쓰는 임시 구현이고, `PageStore`만 맞추면 DB 구현으로 바꿀 수 있습니다.

저장 키는 (document_id, sha256)입니다. document_id는 PDF가 바뀌어도 같을 수 있으므로
(seed가 같은 행의 sha256만 갱신), 해시가 다른 결과를 서로 덮어쓰지 않습니다.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Protocol

from pdf_parser.models import DocRef, ParsedDocument, ParsedPage


class PageStore(Protocol):
    def save(self, parsed: ParsedDocument) -> None:
        """문서 버전 1건의 모든 페이지를 한 번에 저장합니다 (일부 페이지만 남지 않게)."""

    def get(self, document_id: str, sha256: str) -> ParsedDocument | None: ...

    def latest(self, document_id: str) -> ParsedDocument | None:
        """그 문서에서 가장 최근에 파싱한 결과 (원본 파일 위치를 찾는 데 씀)."""


class InMemoryPageStore:
    """테스트용."""

    def __init__(self) -> None:
        self._items: dict[tuple[str, str], ParsedDocument] = {}

    def save(self, parsed: ParsedDocument) -> None:
        self._items[(str(parsed.document.document_id), parsed.document.sha256)] = parsed

    def get(self, document_id: str, sha256: str) -> ParsedDocument | None:
        return self._items.get((document_id, sha256))

    def latest(self, document_id: str) -> ParsedDocument | None:
        found = [p for (doc_id, _), p in self._items.items() if doc_id == document_id]
        return max(found, key=lambda p: p.parsed_at, default=None)


class JsonDirPageStore:
    """로컬 디렉터리에 `<root>/<document_id>/<sha256>.json`으로 저장합니다.

    저장 위치는 커밋되지 않는 경로(예: 저장소 최상위 `/storage/`, .gitignore 대상)를 쓰세요.
    """

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def _path(self, document_id: str, sha256: str) -> Path:
        return self.root / document_id / f"{sha256}.json"

    def save(self, parsed: ParsedDocument) -> None:
        doc = parsed.document
        target = self._path(str(doc.document_id), doc.sha256)
        target.parent.mkdir(parents=True, exist_ok=True)
        body = {
            "document_id": str(doc.document_id),
            "version": doc.version,
            "sha256": doc.sha256,
            "source_path": parsed.source_path,
            "parser_version": parsed.parser_version,
            "parsed_at": parsed.parsed_at,
            "pages": [{"page": p.page, "text": p.text} for p in parsed.pages],
        }
        # 임시 파일에 다 쓴 뒤 이름을 바꿔, 중간에 실패해도 반쯤 쓴 파일이 남지 않게 함
        fd, tmp = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(body, fh, ensure_ascii=False)
            os.replace(tmp, target)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def get(self, document_id: str, sha256: str) -> ParsedDocument | None:
        path = self._path(document_id, sha256)
        return self._load(path) if path.exists() else None

    def latest(self, document_id: str) -> ParsedDocument | None:
        folder = self.root / document_id
        if not folder.is_dir():
            return None
        found = [self._load(p) for p in folder.glob("*.json")]
        return max(found, key=lambda p: p.parsed_at, default=None)

    @staticmethod
    def _load(path: Path) -> ParsedDocument:
        body = json.loads(path.read_text(encoding="utf-8"))
        doc = DocRef(body["document_id"], body["version"], body["sha256"])
        pages = tuple(
            ParsedPage(doc, p["page"], p["text"], body["parser_version"])
            for p in sorted(body["pages"], key=lambda p: p["page"])
        )
        return ParsedDocument(doc, body["source_path"], body["parser_version"], body["parsed_at"], pages)
