"""Existing document_chunks, one dedicated database per experiment. No DDL."""

from dataclasses import dataclass
import uuid

from pgvector import Vector
from sqlalchemy import create_engine, text

from rag_step1.embedding import validate_vectors
from rag_step1.local_db import require_isolated_url

EXPERIMENTS = {"structure": "structure-v1-800", "fixed": "fixed-v1-500"}


class StaleDocument(ValueError):
    pass


@dataclass(frozen=True)
class DocumentSource:
    document_id: uuid.UUID
    doc_key: str
    version: str
    sha256: str


class ChunkStore:
    def __init__(self, url: str, experiment: str):
        if experiment not in EXPERIMENTS:
            raise ValueError("Unknown experiment")
        self.experiment = experiment
        self.chunker_version = EXPERIMENTS[experiment]
        parsed = require_isolated_url(url, experiment)
        self.engine = create_engine(parsed, pool_pre_ping=True, hide_parameters=True)
        with self.engine.connect() as conn:
            database = conn.execute(text("SELECT current_database()")).scalar_one()
            if database not in (f"auditflow_rag_{experiment}", f"auditflow_rag_test_{experiment}"):
                raise ValueError("Refusing a non-isolated/mismatched experiment database")
            kind = conn.execute(text("""
                SELECT format_type(a.atttypid,a.atttypmod)
                FROM pg_attribute a WHERE a.attrelid='public.document_chunks'::regclass
                  AND a.attname='embedding'
            """)).scalar_one()
            if kind != "vector(1024)":
                raise ValueError("Existing schema must contain embedding VECTOR(1024)")
            mixed = conn.execute(text("SELECT count(*) FROM public.document_chunks WHERE chunker_version != :v"),
                                 {"v": self.chunker_version}).scalar_one()
            if mixed:
                raise ValueError("Database already contains a different chunker experiment")

    def sources(self) -> list[DocumentSource]:
        # No raw_metadata, labels, query text, or workbook in the indexing path.
        with self.engine.connect() as conn:
            return [DocumentSource(*row) for row in conn.execute(text(
                "SELECT id,doc_key,version,sha256 FROM public.documents ORDER BY doc_key"))]

    def _check_chunks(self, source, chunks):
        if not chunks or [c.chunk_index for c in chunks] != list(range(len(chunks))):
            raise ValueError("Expected nonempty consecutive chunk sequence")
        if any((c.document_id, c.document_sha256, c.chunker_version) !=
               (source.document_id, source.sha256, self.chunker_version) for c in chunks):
            raise ValueError("Document/hash/experiment mismatch")
        if any(not c.index_text.strip() or c.page_start < 1 or c.page_end < c.page_start for c in chunks):
            raise ValueError("Empty index_text or invalid page range")

    def complete(self, source, chunks, model_tag: str) -> bool:
        self._check_chunks(source, chunks)
        with self.engine.connect() as conn:
            return self._complete(conn, source, chunks, model_tag)

    def _complete(self, conn, source, chunks, model_tag):
        current = conn.execute(text("SELECT sha256 FROM public.documents WHERE id=:id"),
                               {"id": source.document_id}).scalar_one()
        if current != source.sha256:
            raise StaleDocument("Document hash changed")
        rows = conn.execute(text("""
            SELECT document_sha256,chunk_index,page_start,page_end,section_path,text,index_text,
                   embedding_model,chunker_version,vector_dims(embedding)
            FROM public.document_chunks WHERE document_id=:id ORDER BY chunk_index
        """), {"id": source.document_id}).all()
        expected = [(source.sha256, c.chunk_index, c.page_start, c.page_end, c.section_path,
                     c.text, c.index_text, model_tag, self.chunker_version, 1024) for c in chunks]
        return [tuple(row) for row in rows] == expected

    def replace(self, source, chunks, vectors, model_tag: str) -> str:
        self._check_chunks(source, chunks)
        vectors = validate_vectors(vectors, len(chunks))
        if not model_tag or len(model_tag) > 128:
            raise ValueError("embedding_model must fit VARCHAR(128)")
        # Inference happens before this transaction; old rows survive any inference/DB failure.
        with self.engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                         {"key": str(source.document_id)})
            current = conn.execute(text("SELECT sha256 FROM public.documents WHERE id=:id FOR UPDATE"),
                                   {"id": source.document_id}).scalar_one()
            if current != source.sha256:
                raise StaleDocument("Document hash changed during inference")
            if self._complete(conn, source, chunks, model_tag):
                return "skipped"
            foreign = conn.execute(text("""
                SELECT count(*) FROM public.document_chunks
                WHERE chunker_version != :version
            """), {"version": self.chunker_version}).scalar_one()
            if foreign:
                raise ValueError("Mixed experiment database")
            conn.execute(text("DELETE FROM public.document_chunks WHERE document_id=:id"),
                         {"id": source.document_id})
            self._insert(conn, source, chunks, vectors, model_tag)
        return "written"

    def _insert(self, conn, source, chunks, vectors, model_tag):
        rows = []
        for chunk, vector in zip(chunks, vectors, strict=True):
            identity = f"{source.document_id}:{source.sha256}:{chunk.chunk_index}"
            rows.append(dict(id=uuid.uuid5(uuid.NAMESPACE_URL, identity), document_id=source.document_id,
                             sha=source.sha256, chunk_index=chunk.chunk_index, page_start=chunk.page_start,
                             page_end=chunk.page_end, section_path=chunk.section_path, text=chunk.text,
                             index_text=chunk.index_text, embedding=Vector(vector).to_text(),
                             model=model_tag, chunker_version=chunk.chunker_version))
        conn.execute(text("""
            INSERT INTO public.document_chunks
            (id,document_id,document_sha256,chunk_index,page_start,page_end,section_path,text,
             index_text,embedding,embedding_model,chunker_version)
            VALUES (:id,:document_id,:sha,:chunk_index,:page_start,:page_end,:section_path,:text,
                    :index_text,CAST(:embedding AS vector),:model,:chunker_version)
        """), rows)

    def current_rows(self, model_tag: str):
        """Future retrieval must use this hash/model guard, never unjoined old rows."""
        with self.engine.connect() as conn:
            return conn.execute(text("""
                SELECT c.document_id,d.doc_key,c.document_sha256,c.chunk_index,c.page_start,c.page_end,
                       c.section_path,c.embedding::text AS embedding
                FROM public.document_chunks c JOIN public.documents d
                  ON d.id=c.document_id AND d.sha256=c.document_sha256
                WHERE c.chunker_version=:version AND c.embedding_model=:model
                ORDER BY d.doc_key,c.chunk_index
            """), {"version": self.chunker_version, "model": model_tag}).mappings().all()
