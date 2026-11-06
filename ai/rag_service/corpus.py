"""Read-only corpus loader for the operational database.

- Takes an SQLAlchemy ``Engine`` (the backend's), opens its **own** connection and makes that transaction
  ``READ ONLY`` before any query, so a bug cannot write through it. The request's session is not touched.
- Same guard as STEP 1 ``current_rows``: only chunks whose ``document_sha256`` equals the current
  ``documents.sha256`` and whose ``embedding_model`` / ``chunker_version`` match the configured values.
  Chunks of an older hash are excluded (never served as current results); their count is reported.
- The experiment loader ``rag_step2.corpus.load_corpus`` and its isolated-URL guard are left unchanged.
"""

from dataclasses import dataclass
import json
import threading

from sqlalchemy import text

from rag_step1.embedding import validate_vectors
from rag_step2.corpus import Corpus, CorpusChunk, CorpusDocument, DocRef

CURRENT_ROWS = """
    FROM public.document_chunks c JOIN public.documents d
      ON d.id = c.document_id AND d.sha256 = c.document_sha256
    WHERE c.chunker_version = :version AND c.embedding_model = :model
"""


class CorpusUnavailable(RuntimeError):
    """No usable corpus (empty, or not configured). The API reports SEARCH_UNAVAILABLE."""


@dataclass(frozen=True)
class CorpusInfo:
    fingerprint: str
    chunks: int
    documents: int
    excluded_stale_or_foreign_rows: int


def _read_only(conn) -> None:
    conn.execute(text("SET TRANSACTION READ ONLY"))
    if conn.execute(text("SHOW transaction_read_only")).scalar_one() != "on":
        raise RuntimeError("Search corpus connection is not read-only")


def _fingerprint(conn, model_tag: str, chunker_version: str) -> tuple[str, int]:
    row = conn.execute(text(f"""
        SELECT count(*), coalesce(md5(string_agg(c.id::text || ':' || c.document_sha256, ',' ORDER BY c.id)), '')
        {CURRENT_ROWS}
    """), {"version": chunker_version, "model": model_tag}).one()
    return row[1], row[0]


def load_operational_corpus(engine, model_tag: str, chunker_version: str) -> tuple[Corpus, CorpusInfo]:
    if not model_tag or not chunker_version:
        raise CorpusUnavailable("Search model tag / chunker version are not configured")
    with engine.connect() as conn:
        _read_only(conn)
        fingerprint, count = _fingerprint(conn, model_tag, chunker_version)
        rows = conn.execute(text(f"""
            SELECT d.id, d.doc_key, d.version, d.sha256, d.title, d.product_code, d.lot_code, d.change_number,
                   d.document_number, d.document_type, d.evidence_type_code,
                   c.chunk_index, c.page_start, c.page_end, c.section_path, c.text, c.index_text,
                   c.embedding::text AS embedding
            {CURRENT_ROWS}
            ORDER BY d.doc_key, c.chunk_index
        """), {"version": chunker_version, "model": model_tag}).mappings().all()
        total = conn.execute(text("SELECT count(*) FROM public.document_chunks")).scalar_one()
        conn.rollback()
    if not rows:
        raise CorpusUnavailable("No current chunks for the configured model tag / chunker version")
    if len(rows) != count:
        raise CorpusUnavailable("Corpus changed while loading; retry")
    documents: dict = {}
    chunks = []
    for r in rows:
        doc = documents.setdefault(r["id"], CorpusDocument(
            DocRef(r["id"], r["version"], r["sha256"]), r["doc_key"], r["title"], r["product_code"], r["lot_code"],
            r["change_number"], r["document_number"], r["document_type"], r["evidence_type_code"]))
        chunks.append(CorpusChunk(doc, r["chunk_index"], r["page_start"], r["page_end"], r["section_path"],
                                  r["text"], r["index_text"]))
    vectors = validate_vectors([json.loads(r["embedding"]) for r in rows], len(rows))
    corpus = Corpus("operational", chunker_version, model_tag, tuple(chunks), vectors)
    return corpus, CorpusInfo(fingerprint, len(rows), len(documents), total - len(rows))


class CorpusCache:
    """Reload only when the current-row fingerprint changes (re-index, hash change, deletion)."""

    def __init__(self, engine, model_tag: str, chunker_version: str, build=None):
        self.engine, self.model_tag, self.chunker_version = engine, model_tag, chunker_version
        self._build = build or (lambda corpus: corpus)
        self._lock = threading.Lock()
        self._value = None  # (fingerprint, built object, info)

    def get(self):
        if not self.model_tag or not self.chunker_version:
            raise CorpusUnavailable("Search model tag / chunker version are not configured")
        with self.engine.connect() as conn:
            _read_only(conn)
            fingerprint, _ = _fingerprint(conn, self.model_tag, self.chunker_version)
            conn.rollback()
        with self._lock:
            if self._value is None or self._value[0] != fingerprint:
                corpus, info = load_operational_corpus(self.engine, self.model_tag, self.chunker_version)
                self._value = (info.fingerprint, self._build(corpus), info)
            return self._value[1], self._value[2]
