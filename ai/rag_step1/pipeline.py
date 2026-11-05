"""PDF -> existing chunker -> checked dense embeddings -> isolated PostgreSQL."""

from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import threading
import time
import sys

import psutil

from chunker import fixed_size_chunks, structure_chunks
from pdf_parser import InMemoryPageStore, PdfPageService
from rag_step1.embedding import validate_vectors
from rag_step1.store import StaleDocument


class Profile:
    def __enter__(self):
        self.start = time.perf_counter()
        self.process = psutil.Process()
        self.peak = self.process.memory_info().rss
        self.stop = threading.Event()
        self.torch = sys.modules.get("torch")
        self.cuda = self.torch is not None and self.torch.cuda.is_available()
        if self.cuda:
            self.torch.cuda.synchronize()
            self.torch.cuda.reset_peak_memory_stats()
        self.thread = threading.Thread(target=self._sample, daemon=True)
        self.thread.start()
        return self

    def _sample(self):
        while not self.stop.wait(.05):
            self.peak = max(self.peak, self.process.memory_info().rss)

    def __exit__(self, *args):
        self.peak = max(self.peak, self.process.memory_info().rss)
        self.stop.set()
        self.thread.join()
        self.seconds = time.perf_counter() - self.start
        self.gpu_peak = self.torch.cuda.max_memory_allocated() if self.cuda else None

    def result(self):
        return {"elapsed_seconds": round(self.seconds, 4), "peak_rss_bytes": self.peak,
                "rss_sample_interval_seconds": .05, "peak_cuda_allocated_bytes": self.gpu_peak}


def write_report(path: Path, report: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def index_document(store, embedder, source, pages):
    chunker = structure_chunks if store.experiment == "structure" else fixed_size_chunks
    chunks = chunker(pages)
    tag = embedder.spec.model_tag
    if store.complete(source, chunks, tag):
        return {"status": "skipped", "chunks": len(chunks), "pages": len(pages)}
    vectors = validate_vectors(embedder.encode([c.index_text for c in chunks]), len(chunks))
    status = store.replace(source, chunks, vectors, tag)
    return {"status": status, "chunks": len(chunks), "pages": len(pages)}


def run_index(store, embedder, pdf_dir: Path, report_path: Path, expected_documents: int = 109):
    sources = store.sources()
    if len(sources) != expected_documents:
        raise ValueError(f"Expected {expected_documents} seeded documents, got {len(sources)}")
    files = {}
    for path in pdf_dir.glob("DOC-*.pdf"):
        key = path.name.split("_", 1)[0]
        if key in files:
            raise ValueError("Multiple PDFs for one doc_key")
        files[key] = path
    if set(files) != {d.doc_key for d in sources}:
        raise ValueError("PDF corpus and seeded documents differ")
    report = {"experiment": store.experiment, "embedding_spec": asdict(embedder.spec),
              "embedding_model": embedder.spec.model_tag, "documents": [], "status": "running"}
    profile = Profile()
    try:
        with profile:
            for source in sources:
                started = time.perf_counter()
                path = files[source.doc_key]
                if hashlib.sha256(path.read_bytes()).hexdigest() != source.sha256:
                    raise StaleDocument(f"{source.doc_key}: PDF differs from documents.sha256; reseed first")
                # One document at a time: do not retain the whole parsed corpus in memory.
                service = PdfPageService(InMemoryPageStore())
                parsed = service.parse_document(path, source.document_id, source.version)
                if parsed.document.sha256 != source.sha256:
                    raise StaleDocument("PDF changed while reading")
                pages = service.get_document_pages(parsed.document)
                outcome = index_document(store, embedder, source, pages)
                report["documents"].append({"doc_key": source.doc_key, "sha256": source.sha256,
                                             "seconds": round(time.perf_counter() - started, 4), **outcome})
                write_report(report_path, report)
        report["status"] = "complete"
    except Exception as exc:
        report["status"] = "failed"
        report["error_type"] = type(exc).__name__
        raise
    finally:
        report["profile"] = profile.result()
        report["chunks"] = sum(d["chunks"] for d in report["documents"])
        report["written_documents"] = sum(d["status"] == "written" for d in report["documents"])
        report["skipped_documents"] = sum(d["status"] == "skipped" for d in report["documents"])
        write_report(report_path, report)
    return report
