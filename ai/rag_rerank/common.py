"""X2 shared helpers. Label-free and DB-free: importable from the separate GPU venv (stdlib + numpy only).

Pre-registered rerank rule (not tuned on dev):
- A: one chunk per document = the representative chunk baseline document RRF already uses.
- B: up to 3 chunks per document from the retrieved BM25/dense chunk lists, ordered by
  (best chunk rank in either list, chunk position). Document score = max chunk score.
- Ties: baseline RRF order. Every candidate document is reranked; Top 5 evaluated.
"""

import hashlib
import json
from pathlib import Path

RERANKER_ID = "BAAI/bge-reranker-v2-m3"
RERANKER_REVISION = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
MAX_LENGTH, DEFAULT_BATCH_SIZE, B_CHUNKS, TOP_K = 512, 16, 3, 5
ARMS = ("A", "B")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_candidates(path: Path, expected_sha256: str) -> dict:
    actual = sha256_file(path)
    if actual != expected_sha256:
        raise ValueError(f"Candidate file hash mismatch: expected {expected_sha256}, got {actual}")
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data["meta"].get("labels_included") is not False:
        raise ValueError("Candidate file must not contain Gold labels")
    return data


def arm_chunks(entry: dict, arm: str) -> list[tuple[str, int]]:
    """[(doc_key, chunk_position)] scored for this arm, in baseline RRF order."""
    if arm == "A":
        return [(d["doc_key"], d["rep_chunk"]) for d in entry["rrf_order"]]
    if arm == "B":
        return [(d["doc_key"], p) for d in entry["rrf_order"] for p in entry["b_chunks"][d["doc_key"]]]
    raise ValueError(arm)


def rerank(entry: dict, arm: str, scores: dict) -> list[tuple[str, float, int]]:
    """Full reranked order [(doc_key, doc score, evidence chunk position)]; ties -> baseline RRF order."""
    order = {d["doc_key"]: i for i, d in enumerate(entry["rrf_order"])}
    best = {}
    for doc, pos in arm_chunks(entry, arm):
        s = scores[str(pos)]
        if doc not in best or s > best[doc][0]:
            best[doc] = (s, pos)
    ranked = sorted(best, key=lambda d: (-best[d][0], order[d]))
    return [(d, best[d][0], best[d][1]) for d in ranked]
