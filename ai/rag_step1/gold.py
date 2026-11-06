"""Evaluation-only XLSX reader. Never import from the indexing path."""

from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path
import re

from openpyxl import load_workbook

OPTIONAL_COLUMNS = ("query_type", "metadata_filters")  # parsed for dev rows only


@dataclass(frozen=True)
class GoldQuery:
    query_id: str
    query: str
    relevant_documents: frozenset[str]
    split: str = "dev"
    query_type: str | None = None
    # Raw Gold label as sorted (key, value) pairs; None = column absent/blank, () = "{}".
    # Mapping to the search scope is the evaluator's job.
    metadata_filters: tuple[tuple[str, str], ...] | None = None


def _parse_filters(raw) -> tuple[tuple[str, str], ...] | None:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    value = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(value, dict) or any(
            not isinstance(k, str) or not isinstance(v, str) for k, v in value.items()):
        raise ValueError("metadata_filters must be a JSON object of strings")
    return tuple(sorted(value.items()))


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
            for name in OPTIONAL_COLUMNS:
                if header.count(name) > 1:
                    raise ValueError("Duplicate Gold Set column")
                if name in header:
                    columns[name] = header.index(name)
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
                optional = {name: row[columns[name]] if name in columns else None for name in OPTIONAL_COLUMNS}
                queries.append(GoldQuery(query_id, query, relevant, query_type=optional["query_type"],
                                         metadata_filters=_parse_filters(optional["metadata_filters"])))
            if dict(counts) != expected_counts:
                raise ValueError(f"Unexpected Gold split counts: {dict(counts)}")
            return DevGold(tuple(queries), dict(counts))
        finally:
            book.close()
