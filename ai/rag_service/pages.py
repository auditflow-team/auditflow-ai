"""[TEMPORARY] Page source for search hits: parse the stored PDF on demand, in memory (contracts §5-F interface).

Why temporary: the agreed final store for parsed pages is the DB ``document_pages`` (adapter: 신예림 track). Until
it exists, search needs page texts for ``page`` / ``snippet`` (``rag_service.hits.locate_page_snippet``). This
module provides the same ``get_document_pages(ref) -> list[ParsedPage]`` callable without a JSON folder or a DB:

- Where a document's PDF is comes from an injected ``locate(document_id) -> (file_name, version) | None``
  (the backend reads ``documents.file_name`` / ``version``). The file must sit inside ``files_dir``
  (``DOCUMENT_STORAGE_PATH``); ``../`` or absolute names are refused like the file API does.
- Parsing reuses ``PdfPageService(InMemoryPageStore())`` unchanged, so the existing checks stay: the SHA-256 is
  computed from the real file bytes, every lookup re-hashes the file and must equal ``ref.sha256``, and the version
  must equal ``ref.version``. A changed file is re-parsed only if it matches the requested ref.
- A missing row, missing file or parser error raises a ``pdf_parser`` error. No text is ever made up.
- Replaceable: anything with the same call signature (e.g. ``PdfPageService(<DB PageStore>).get_document_pages``)
  can be passed to the search runtime instead.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
import threading

from pdf_parser import (DocumentFileNotFoundError, DocumentNotParsedError, InMemoryPageStore, ParsedPage,
                        PdfPageService)
from pdf_parser.models import DocRefLike

Locate = Callable[[object], "tuple[str | None, str] | None"]  # document_id -> (file_name, version) or None


class StoredPdfPageSource:
    """Callable page source: ``source(ref) -> list[ParsedPage]``. Thread-safe; parses each document at most once
    per file content."""

    def __init__(self, files_dir: str | Path, locate: Locate):
        root = Path(files_dir)
        if not root.is_dir():
            raise DocumentFileNotFoundError(f"Document storage folder does not exist: {root}")
        self.root = root.resolve()
        self._locate = locate
        self._service = PdfPageService(InMemoryPageStore())
        self._lock = threading.Lock()

    def _path(self, document_id) -> tuple[Path, str]:
        found = self._locate(document_id)
        if found is None:
            raise DocumentNotParsedError(f"Document {document_id} is not registered")
        file_name, version = found
        if not file_name:
            raise DocumentFileNotFoundError(f"Document {document_id} has no registered file")
        path = (self.root / file_name).resolve()
        if not path.is_relative_to(self.root) or not path.is_file():
            raise DocumentFileNotFoundError(f"Document file not found in storage: {file_name}")
        return path, version

    def __call__(self, ref: DocRefLike) -> list[ParsedPage]:
        try:
            return self._service.get_document_pages(ref)
        except DocumentNotParsedError:
            pass  # not parsed yet (or the file changed since): parse the current file once, then check again
        with self._lock:
            try:
                return self._service.get_document_pages(ref)  # another thread may have parsed it meanwhile
            except DocumentNotParsedError:
                path, version = self._path(ref.document_id)
                self._service.parse_document(path, ref.document_id, version)
        return self._service.get_document_pages(ref)  # hash / version checks of the existing service

    get_document_pages = __call__
