"""Observation-only instrumentation for final real integration verification.

No dependency overrides, mock responses, routing overrides or prompt edits.
Raw diagnostics stay in the isolated /artifacts volume (not source logs).
"""
import hashlib
import json
from pathlib import Path
import threading
import time

from rag_focus_eval.simple import focus_simple as F
from rag_service.answer import LocalAnswerGenerator
from rag_service.router import JevRouter
from rag_service.simple_answer import SimpleAnswerGenerator

OUT = Path('/artifacts/trace.jsonl')
lock = threading.Lock()


def record(kind, **data):
    with lock:
        with OUT.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({'kind': kind, 'time': time.time(), **data}, default=str, ensure_ascii=False) + '\n')


route_original = JevRouter.route


def route(self, query):
    result = route_original(self, query)
    record('jev', query_sha256=hashlib.sha256(query.encode()).hexdigest(), **result.__dict__)
    return result


JevRouter.route = route
legacy_original = LocalAnswerGenerator.generate


def legacy(self, *args, **kwargs):
    record('legacy_generator_called')
    return legacy_original(self, *args, **kwargs)


LocalAnswerGenerator.generate = legacy
run_original = F.Service.run


def run(self, chunks, page_source, request_text, hits, allowed_document_ids, **kwargs):
    hits = list(hits)
    record('simple_run', contract=F.contract_fingerprint(),
           hits=[{'document': h.document.__dict__, 'chunk_count': sum(c.document.ref == h.document for c in chunks),
                  'body_chars': sum(len(c.text) for c in chunks if c.document.ref == h.document)} for h in hits])
    result = run_original(self, chunks, page_source, request_text, hits, allowed_document_ids, **kwargs)
    for item in result:
        record('document_result', **item.__dict__)
    return result


F.Service.run = run
generate_original = SimpleAnswerGenerator.generate_documents


def generate(self, *args, **kwargs):
    t0 = time.perf_counter()
    result = generate_original(self, *args, **kwargs)
    record('simple_answer', status=result.status, reason=result.reason,
           elapsed_ms=round((time.perf_counter() - t0) * 1000, 1),
           claims=len(result.claims), citations=len(result.citations), model=result.model)
    return result


SimpleAnswerGenerator.generate_documents = generate
record('startup', contract=F.contract_fingerprint())

if __name__ == '__main__':
    import uvicorn
    uvicorn.run('app.main:app', host='0.0.0.0', port=8000)
