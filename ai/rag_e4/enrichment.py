"""Metadata header for search-side text (E4). Fixed before the experiment run; not tuned on dev results.

Allowed fields only (2026-11-06 decision): document number, document title, document type,
evidence type code + its official display name from ``app.master_data.EVIDENCE_TYPES``,
product code, Lot code, change number. All values come from the ``documents`` row (DB canonical
copy of the Excel master) and the master data module; nothing is derived from Gold labels.

Never included: approval status, disclosure class, effective dates, raw_metadata, doc_key,
Gold labels, or any hand-written alias.
"""

from app.master_data import EVIDENCE_TYPES

from rag_step2.corpus import Corpus, CorpusDocument

HEADER_VERSION = "meta-header-v1"
HEADER_PREFIX = "[문서정보]"


def build_header(document: CorpusDocument) -> str:
    code = document.evidence_type_code
    evidence = None
    if code:
        label = EVIDENCE_TYPES.get(code)
        evidence = f"{code} ({label})" if label else code
    fields = (("문서번호", document.document_number), ("문서명", document.title),
              ("문서유형", document.document_type), ("증빙유형", evidence),
              ("제품", document.product_code), ("Lot", document.lot_code), ("변경번호", document.change_number))
    return HEADER_PREFIX + " " + " | ".join(f"{name}: {value}" for name, value in fields if value)


def enriched_texts(corpus: Corpus) -> list[str]:
    """Header + the unchanged STEP 1 ``index_text`` for every chunk (in corpus order)."""
    return [f"{build_header(c.document)}\n{c.index_text}" for c in corpus.chunks]
