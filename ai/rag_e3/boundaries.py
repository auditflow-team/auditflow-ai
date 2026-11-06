"""Table / section boundary preservation for any chunking of a document (E3).

The reference marks come from the Structure-aware chunker's own block parser (``chunker.structure._blocks``):
- table: a maximal run of consecutive table blocks (blank-only and page-furniture blocks do not break a run)
- table row: each non-blank line of a table block
- heading: an ``N.`` / ``N.M`` section heading line

Metrics per chunking (character spans ``char_start``/``char_end`` of each chunk over the document source text):
- ``tables_split``: tables that contain an internal chunk boundary
- ``table_rows_cut``: table rows with a chunk boundary strictly inside the row
- ``chunks_with_inner_heading``: chunks that contain a heading which is not at the chunk start

The same marks are used for every chunker, so the Structure chunker is not graded by different rules.
"""

from dataclasses import dataclass

from chunker.document import load
from chunker.structure import _blocks


@dataclass(frozen=True)
class Marks:
    headings: tuple[int, ...]
    tables: tuple[tuple[int, int], ...]
    rows: tuple[tuple[int, int], ...]


def document_marks(pages) -> Marks:
    doc = load(pages)
    headings, tables, rows = [], [], []
    run = None
    for block in _blocks(doc):
        content = [ln for ln in block.lines if not ln.blank]
        if block.kind == "table":
            start, end = content[0].start, content[-1].end
            run = (run[0], end) if run else (start, end)
            rows.extend((ln.start, ln.end) for ln in content)
            continue
        if block.kind == "heading":
            headings.append(block.lines[0].start)
        if block.kind != "furniture" and content and run:
            tables.append(run)
            run = None
    if run:
        tables.append(run)
    return Marks(tuple(headings), tuple(tables), tuple(rows))


def boundary_metrics(marks_per_document, chunks_per_document) -> dict:
    tables = tables_split = rows = rows_cut = chunks = inner_heading = 0
    for marks, doc_chunks in zip(marks_per_document, chunks_per_document, strict=True):
        cuts = [c.char_start for c in doc_chunks[1:]]
        chunks += len(doc_chunks)
        inner_heading += sum(any(c.char_start < h < c.char_end for h in marks.headings) for c in doc_chunks)
        tables += len(marks.tables)
        tables_split += sum(any(s < b < e for b in cuts) for s, e in marks.tables)
        rows += len(marks.rows)
        rows_cut += sum(any(s < b < e for b in cuts) for s, e in marks.rows)
    return {"chunks": chunks, "tables": tables, "tables_split": tables_split, "table_rows": rows,
            "table_rows_cut": rows_cut, "chunks_with_inner_heading": inner_heading}
