"""Frozen simple-1.1 document summaries adapted to the existing EA contract.

SIMULATION / NOT FOR REGULATORY USE. No external backend or legacy EA prompt.
"""
from __future__ import annotations

import re
import threading

from rag_service.answer import (ANSWERED, NO_EVIDENCE, UNAVAILABLE, Citation, Claim,
                                ExternalAnswerBackendRejected, GroundedAnswer)
from rag_focus_eval.simple import focus_simple as F
from rag_service.document_focus import build_lines, build_sections, line_page

CONTRACT = "b86ace6574de1d8c"
# Preserve the experiment's one-at-a-time Ollama execution across HTTP requests.
_validation_lock = threading.Lock()


class SimpleAnswerGenerator:
    runs_locally = True
    prompt_version = F.PROMPT_VERSION

    def __init__(self, backend):
        if getattr(backend, "runs_locally", None) is not True:
            raise ExternalAnswerBackendRejected("LOCAL_BACKEND_REQUIRED")
        if F.contract_fingerprint() != CONTRACT:
            raise ValueError("SIMPLE_CONTRACT_MISMATCH")
        self.backend = backend

    @property
    def model(self):
        return self.backend.model

    def generate_documents(self, request_text, chunks, page_source, hits, allowed, scope):
        if getattr(self.backend, "runs_locally", None) is not True:
            return GroundedAnswer(UNAVAILABLE, "EXTERNAL_ANSWER_BLOCKED")
        # Exact Top5 DocRefs, ACL and original Action Item scope. Pass every
        # stored body chunk, never ranked evidence excerpts or contextual text.
        refs = {h.document for h in hits if h.document.document_id in allowed}
        selected = tuple(c for c in chunks if c.document.ref in refs and scope.allows(c.document))
        pages = {}

        def cached_pages(ref):
            if ref not in pages:
                pages[ref] = tuple(page_source(ref))
            return pages[ref]

        with _validation_lock:
            results = F.Service(self.backend, max_parallel=1).run(
                selected, cached_pages, request_text, hits, allowed)
        claims, citations = [], []
        for hit, result in zip(hits, results):
            if result.status != F.SUMMARY:
                continue
            lines = {ln.line_no: ln for ln in build_lines(build_sections(selected, hit.document))}
            for sentence in result.sentences:
                pending = []
                for section, page in sentence["sources"]:
                    evidence = [lines[n] for n in sentence["lines"]
                                if lines[n].section.section_path == section
                                and line_page(lines[n], pages[hit.document]) == page]
                    # Return a continuous *parser page* excerpt containing all
                    # evidence lines on this source, not concatenated quotations.
                    source = next((p for p in pages[hit.document] if p.page == page), None)
                    text = re.sub(r"\s+", "", source.text) if source else ""
                    spans = []
                    for ln in evidence:
                        q = re.sub(r"\s+", "", ln.text)
                        start = text.find(q)
                        if start < 0:
                            break
                        spans.append((start, start + len(q)))
                    if not spans or len(spans) != len(evidence):
                        pending = []
                        break
                    # Map whitespace-free offsets back into the original page.
                    positions = [i for i, ch in enumerate(source.text) if not ch.isspace()]
                    a, b = min(x[0] for x in spans), max(x[1] for x in spans)
                    quote = " ".join(source.text[positions[a]:positions[b - 1] + 1].split())
                    pending.append((section, page, quote))
                # Existing claims have one citation each. Repeat a sentence for
                # each verified source so no source is silently lost.
                for section, page, quote in pending:
                    cid = f"C{len(citations) + 1}"
                    citations.append(Citation(cid, f"D{len(citations) + 1}", hit.document,
                                              hit.title, page, section, quote))
                    claims.append(Claim(sentence["text"], cid))
        status = ANSWERED if claims else (UNAVAILABLE if any(r.status == UNAVAILABLE for r in results) else NO_EVIDENCE)
        reason = None if claims else ("DOCUMENT_SUMMARIES_UNAVAILABLE" if status == UNAVAILABLE else "NO_VERIFIED_RELATED_CONTENT")
        return GroundedAnswer(status, reason, tuple(claims), tuple(citations), model=self.model,
                              input_tokens=sum(r.input_tokens or 0 for r in results),
                              output_tokens=sum(r.output_tokens or 0 for r in results),
                              latency_ms=sum(r.latency_ms or 0 for r in results),
                              meta={"contract": CONTRACT, "document_statuses": [r.status for r in results]})
