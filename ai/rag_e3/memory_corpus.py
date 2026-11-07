"""In-memory corpora for E3 (no DB writes).

Document identity and metadata are read read-only from the Structure experiment DB ``documents`` table;
PDF bytes must match ``documents.sha256`` before parsing. Chunks are produced with the existing chunkers,
ordered like ``rag_step2.corpus.load_corpus`` (doc_key, chunk_index) so position-based tie-breaking is
identical. Vectors are computed with the pinned BGE-M3 and cached under a local path only.
"""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import time

import numpy as np
from sqlalchemy import text

from pdf_parser import InMemoryPageStore, PdfPageService
from rag_step1.store import StaleDocument
from rag_step2.corpus import Corpus, CorpusChunk, CorpusDocument, DocRef, read_only_engine


@dataclass(frozen=True)
class Source:
    document: CorpusDocument
    path: Path


def load_sources(url: str, experiment: str, pdf_dir: Path) -> list[Source]:
    engine = read_only_engine(url, experiment)
    try:
        with engine.connect() as conn:
            if conn.execute(text("SHOW transaction_read_only")).scalar_one() != "on":
                raise RuntimeError("Source session is not read-only")
            rows = conn.execute(text("""
                SELECT id, doc_key, version, sha256, title, product_code, lot_code, change_number,
                       document_number, document_type, evidence_type_code
                FROM public.documents ORDER BY doc_key
            """)).mappings().all()
    finally:
        engine.dispose()
    files = {}
    for path in pdf_dir.glob("DOC-*.pdf"):
        key = path.name.split("_", 1)[0]
        if key in files:
            raise ValueError("Multiple PDFs for one doc_key")
        files[key] = path
    if set(files) != {r["doc_key"] for r in rows}:
        raise ValueError("PDF corpus and documents table differ")
    return [Source(CorpusDocument(DocRef(r["id"], r["version"], r["sha256"]), r["doc_key"], r["title"],
                                  r["product_code"], r["lot_code"], r["change_number"], r["document_number"],
                                  r["document_type"], r["evidence_type_code"]), files[r["doc_key"]])
            for r in rows]


def parse_sources(sources: list[Source]) -> list[list]:
    pages = []
    for s in sources:
        if hashlib.sha256(s.path.read_bytes()).hexdigest() != s.document.ref.sha256:
            raise StaleDocument(f"{s.document.doc_key}: PDF differs from documents.sha256")
        service = PdfPageService(InMemoryPageStore())
        parsed = service.parse_document(s.path, s.document.ref.document_id, s.document.ref.version)
        if parsed.document.sha256 != s.document.ref.sha256:
            raise StaleDocument("PDF changed while reading")
        pages.append(service.get_document_pages(parsed.document))
    return pages


def chunk_all(pages_per_document, chunker, **kwargs) -> list[list]:
    return [chunker(pages, **kwargs) for pages in pages_per_document]


def to_corpus(name: str, chunker_version: str, model_tag: str, sources, chunks_per_document, vectors) -> Corpus:
    chunks = tuple(CorpusChunk(s.document, c.chunk_index, c.page_start, c.page_end, c.section_path, c.text, c.index_text)
                   for s, doc_chunks in zip(sources, chunks_per_document, strict=True) for c in doc_chunks)
    if vectors.shape[0] != len(chunks):
        raise ValueError("vectors must align with chunks")
    return Corpus(name, chunker_version, model_tag, chunks, vectors)


def embed_cached(embedder, texts: list[str], cache_dir: Path, label: str) -> tuple[np.ndarray, dict]:
    import torch
    key = hashlib.sha256(json.dumps([embedder.spec.model_tag, label, texts], ensure_ascii=False).encode()).hexdigest()[:24]
    vec_path, meta_path = cache_dir / f"{label}-{key}.npy", cache_dir / f"{label}-{key}.json"
    if vec_path.exists() and meta_path.exists():
        return np.load(vec_path), {**json.loads(meta_path.read_text(encoding="utf-8")), "loaded_from_cache": True}
    cuda = torch.cuda.is_available() and embedder.spec.device == "cuda"
    if cuda:
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
    started = time.perf_counter()
    vectors = embedder.encode(texts)  # STEP 1 checks: 1024-d, finite, non-zero, no silent truncation
    if cuda:
        torch.cuda.synchronize()
    meta = {"label": label, "cache_key": key, "chunks": len(texts),
            "embedding_seconds": round(time.perf_counter() - started, 4),
            "peak_cuda_allocated_bytes": torch.cuda.max_memory_allocated() if cuda else None,
            "device": embedder.spec.device, "batch_size": embedder.spec.batch_size}
    cache_dir.mkdir(parents=True, exist_ok=True)
    np.save(vec_path, vectors)
    meta_path.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return vectors, {**meta, "loaded_from_cache": False}


def compare_corpora(memory: Corpus, stored: Corpus) -> dict:
    """Chunk-by-chunk equality of text fields and cosine similarity of vectors (same order required)."""
    key = lambda c: (c.document.doc_key, c.chunk_index, c.page_start, c.page_end, c.section_path)
    same_keys = [key(c) for c in memory.chunks] == [key(c) for c in stored.chunks]
    result = {"chunks_memory": len(memory.chunks), "chunks_stored": len(stored.chunks), "same_chunk_keys": same_keys}
    if not same_keys:
        return result
    result["text_equal"] = all(a.text == b.text for a, b in zip(memory.chunks, stored.chunks))
    result["index_text_equal"] = all(a.index_text == b.index_text for a, b in zip(memory.chunks, stored.chunks))
    cos = np.sum(memory.vectors * stored.vectors, axis=1) / (
        np.linalg.norm(memory.vectors, axis=1) * np.linalg.norm(stored.vectors, axis=1))
    result.update({"cosine_min": float(cos.min()), "cosine_mean": float(cos.mean()),
                   "max_abs_component_diff": float(np.abs(memory.vectors - stored.vectors).max()),
                   "rows_below_0.9999": int((cos < 0.9999).sum())})
    return result
