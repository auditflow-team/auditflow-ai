"""B0 Top5 안에서 근거 원문 추출 (EVIDENCE_ANSWER). 담당: 최윤지. SIMULATION / NOT FOR REGULATORY USE.

- 검색 범위: **B0가 이미 반환한 Top5 문서 ∩ ACL 허용 문서**만. ``AclRetriever.with_acl``에 이 교집합을 넣고, 같은
  contract Scope로 ``rank_chunks``를 다시 실행합니다. Top5 밖 문서·ACL 밖 문서·Scope 밖 문서는 후보가 될 수 없습니다.
- 근거 단위: 그 문서들의 **원문 청크**(검색 hit의 200자 snippet이 아님). 청크 원문이 파서 페이지 원문에 그대로 있는지
  ``locate_page_snippet``(기존 hit 검증과 같은 함수)으로 확인하고, 페이지 범위와 소제목(section_path)을 붙입니다.
- DocRef(document_id·version·sha256)는 Top5 hit의 DocRef와 같아야 합니다. 다르면 근거로 쓰지 않습니다.
- 생성·요약·재작성 없음. 판단 필드 없음.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from rag_service.hits import AclRetriever, HitInconsistency, locate_page_snippet
from rag_step2.scope import Scope

MODE, DEPTH = "hybrid", 50  # 청크 단위 RRF (같은 BM25·dense 표현, Top5 문서 안에서만)
MAX_EVIDENCE, MAX_PER_DOCUMENT = 8, 3


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


@dataclass(frozen=True)
class Evidence:
    evidence_id: str  # "E1".. (응답 안에서만 유효)
    document: object  # DocRef (document_id, version, sha256)
    title: str
    page_start: int
    page_end: int
    section_path: str | None
    text: str  # 청크 원문 (파서 페이지 원문의 연속 구간)
    page_texts: tuple[tuple[int, str], ...]  # 청크가 걸친 페이지들의 원문 (인용 페이지 확인용)
    first_page: int  # 청크에서 글자가 처음 보이는 페이지

    def page_of(self, quote: str) -> int | None:
        """인용 구절이 들어 있는 페이지. 청크 원문과 해당 페이지 원문 모두에 있어야 함. 없으면 None."""
        q = normalize(quote)
        if not q or q not in normalize(self.text):
            return None
        for page, text in self.page_texts:
            if q in normalize(text):
                return page
        return None


def extract_evidence(retriever: AclRetriever, query: str, scope: Scope, allowed_document_ids, hits,
                     page_source, *, max_evidence: int = MAX_EVIDENCE,
                     max_per_document: int = MAX_PER_DOCUMENT) -> list[Evidence]:
    hit_refs = {h.document.document_id: h for h in hits}
    top_ids = set(hit_refs) & set(allowed_document_ids)
    if not top_ids:
        return []
    scoped = retriever.with_acl(top_ids)  # ACL 허용 ∩ Top5 만 남는 마스크 (Top5 밖으로 확장 불가)
    out, per_doc = [], {}
    for position, _ in scoped.rank_chunks(query, MODE, scope, DEPTH):
        chunk = scoped.corpus.chunks[position]
        ref = chunk.document.ref
        hit = hit_refs.get(ref.document_id)
        if hit is None or hit.document != ref:  # defense in depth: 같은 문서 버전·해시만
            continue
        if per_doc.get(ref.document_id, 0) >= max_per_document:
            continue
        pages = page_source(ref)
        first_page, _ = locate_page_snippet(chunk, pages)  # 원문 대조 실패 시 HitInconsistency
        span = tuple((p.page, p.text) for p in pages if chunk.page_start <= p.page <= chunk.page_end)
        text = chunk.text.strip()
        if not text:
            continue
        per_doc[ref.document_id] = per_doc.get(ref.document_id, 0) + 1
        out.append(Evidence(f"E{len(out) + 1}", ref, hit.title, chunk.page_start, chunk.page_end,
                            chunk.section_path, text, span, first_page))
        if len(out) == max_evidence:
            break
    for ev in out:
        if ev.document.document_id not in top_ids:
            raise HitInconsistency("evidence outside Top5 ∩ ACL")
    return out
