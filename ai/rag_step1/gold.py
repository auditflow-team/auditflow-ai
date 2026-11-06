"""Evaluation-only XLSX reader. Never import from the indexing path."""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import re

from openpyxl import load_workbook


@dataclass(frozen=True)
class GoldQuery:
    query_id: str
    query: str
    relevant_documents: frozenset[str]
    split: str = "dev"


@dataclass(frozen=True)
class DevGold:
    queries: tuple[GoldQuery, ...]
    split_counts: dict[str, int]


def load_dev_gold(path: Path, expected_counts: dict | None = None) -> DevGold:
    expected_counts = {"dev": 30, "holdout": 18} if expected_counts is None else expected_counts
    with path.open("rb") as stream:
        book = load_workbook(stream, read_only=True, data_only=True)
        try:
            rows = iter(book["Gold Set"].values)
            header = next(rows)
            required = ("query_id", "query", "relevant_doc_ids", "split")
            if any(header.count(name) != 1 for name in required):
                raise ValueError("Missing/duplicate Gold Set column")
            columns = {name: header.index(name) for name in required}
            counts, ids, queries = Counter(), set(), []
            for row in rows:
                if not any(row):
                    continue
                split = row[columns["split"]]
                if split not in ("dev", "holdout"):
                    raise ValueError("Unknown Gold split")
                counts[split] += 1
                query_id = row[columns["query_id"]]
                if not isinstance(query_id, str) or not query_id.strip() or query_id in ids:
                    raise ValueError("Invalid/duplicate query_id")
                ids.add(query_id)
                # Holdout content/labels are deliberately not parsed or returned.
                if split == "holdout":
                    continue
                query = row[columns["query"]]
                if not isinstance(query, str) or not query.strip():
                    raise ValueError("Empty dev query")
                raw = row[columns["relevant_doc_ids"]]
                relevant = frozenset(part.strip() for part in str(raw or "").split("|") if part.strip())
                if any(not re.fullmatch(r"DOC-\d{3}", doc) for doc in relevant):
                    raise ValueError("Invalid document relevance label")
                queries.append(GoldQuery(query_id, query, relevant))
            if dict(counts) != expected_counts:
                raise ValueError(f"Unexpected Gold split counts: {dict(counts)}")
            return DevGold(tuple(queries), dict(counts))
        finally:
            book.close()
