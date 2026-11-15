"""평가용 코퍼스 스냅샷 (실험 전용) — DB·PDF 파서 없이 같은 입력을 재현하기 위한 파일. SIMULATION / NOT FOR REGULATORY USE.

``export_snapshot``: 운영과 같은 코퍼스(DB 읽기 전용)와 PDF 페이지 원문(``StoredPdfPageSource``)에서, 고정 입력의 Top 5 문서
(DocRef 기준)마다 **저장 청크 전체**와 **PDF 페이지 원문**을 JSON으로 씁니다. 문서 원문이 들어 있으므로 Git에 올리지 않습니다.
``load_snapshot``: 같은 ``CorpusChunk``/``DocRef`` 객체와 ``page_source(ref)``를 돌려줍니다 → ``build_sections``/``build_lines``/``line_page``가 같은 값을 냄.

동일성은 두 가지로 확인합니다: (1) 스냅샷으로 렌더링한 입력의 SHA-256이 동결 입력과 같음(다르면 ``run``이 그 문서를 호출하지 않음),
(2) 저장된 GPT 원출력을 스냅샷으로 다시 검증한 결과가 DB 경로 결과와 같음.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import uuid

from rag_step2.corpus import CorpusChunk, CorpusDocument, DocRef

FORMAT = "focus-corpus-snapshot-1"


@dataclass(frozen=True)
class SnapshotPage:
    page: int
    text: str


@dataclass(frozen=True)
class SnapshotInfo:
    fingerprint: str


@dataclass(frozen=True)
class SnapshotConfig:
    model_tag: str
    chunker_version: str


def export_snapshot(items, chunks, page_source, *, fingerprint, model_tag, chunker_version) -> dict:
    by_key = {}
    for c in chunks:
        by_key.setdefault(c.document.doc_key, c.document)
    docs = []
    for key in sorted({k for it in items for k in it["top5"]}):
        d = by_key[key]
        mine = sorted((c for c in chunks if c.document.ref == d.ref), key=lambda c: c.chunk_index)
        pages = page_source(d.ref)
        docs.append({"doc_key": d.doc_key, "document_id": str(d.ref.document_id), "version": d.ref.version, "sha256": d.ref.sha256,
                     "title": d.title, "product_code": d.product_code, "lot_code": d.lot_code, "change_number": d.change_number,
                     "document_number": d.document_number, "document_type": d.document_type, "evidence_type_code": d.evidence_type_code,
                     "chunks": [{"chunk_index": c.chunk_index, "page_start": c.page_start, "page_end": c.page_end,
                                 "section_path": c.section_path, "text": c.text, "index_text": c.index_text} for c in mine],
                     "pages": [{"page": p.page, "text": p.text} for p in pages]})
    return {"format": FORMAT, "corpus_fingerprint": fingerprint, "model_tag": model_tag, "chunker_version": chunker_version,
            "documents": docs}


def load_snapshot(path):
    data = json.loads(open(path, encoding="utf-8").read())
    if data.get("format") != FORMAT:
        raise SystemExit(f"unknown snapshot format: {data.get('format')!r}")
    chunks, pages = [], {}
    for d in data["documents"]:
        ref = DocRef(uuid.UUID(d["document_id"]), d["version"], d["sha256"])
        doc = CorpusDocument(ref, d["doc_key"], d["title"], d["product_code"], d["lot_code"], d["change_number"],
                             d.get("document_number"), d.get("document_type"), d.get("evidence_type_code"))
        chunks += [CorpusChunk(doc, c["chunk_index"], c["page_start"], c["page_end"], c["section_path"], c["text"], c["index_text"])
                   for c in d["chunks"]]
        pages[ref] = [SnapshotPage(p["page"], p["text"]) for p in d["pages"]]

    def page_source(ref):
        return pages[ref]
    return (tuple(chunks), page_source, SnapshotConfig(data["model_tag"], data["chunker_version"]),
            SnapshotInfo(data["corpus_fingerprint"]))


def file_sha256(path) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()
