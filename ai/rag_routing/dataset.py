"""R1 Dev38 로더: 라우팅 라벨 파일을 원본 Gold v2(dev 30)·Content v1(dev 8)과 대조해 읽습니다.

SIMULATION / NOT FOR REGULATORY USE. 평가 전용이며 검색·색인 경로에서 import하지 않습니다.

- 라벨(``route``)은 라벨 파일에서만 옵니다. 원본의 ``expected_route``(검색 평가용)는 읽지 않습니다.
- 질문 원문은 원본과 **정확히** 같아야 합니다. 다르면 ``DatasetMismatch``로 멈춥니다(평가를 진행하지 않음).
- Holdout: Gold v2는 holdout을 파싱하지 않는 ``rag_step1.gold.load_dev_gold``로 읽고, Content v1은 ``split``이
  ``dev``가 아닌 행의 다른 필드를 읽지 않습니다. 라벨 파일에 holdout ID가 있으면 멈춥니다.
- 원본 파일은 읽기만 합니다.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LABELS_PATH = ROOT / "ai" / "rag_routing" / "labels" / "route_labels_dev38_v1.json"
GOLD_XLSX = ROOT / "backend" / "dummy_data" / "AuditFlow_AI_문서더미_109건.xlsx"
CONTENT_JSON = ROOT / "backend" / "dummy_data" / "content_v1" / "content_v1.json"
LABELS = ("DOCUMENT_SEARCH", "EVIDENCE_ANSWER")
EXPECTED_COUNTS = {"DOCUMENT_SEARCH": 30, "EVIDENCE_ANSWER": 8}
EXPECTED_SOURCES = {"gold_v2": 30, "content_v1": 8}
GOLD_V2_HOLDOUT_IDS = frozenset(f"G{n:03d}" for n in range(31, 49))
CONTENT_V1_HOLDOUT_IDS = frozenset({"G052", "G055", "G057", "G060"})


class DatasetMismatch(ValueError):
    """라벨 파일과 원본 데이터가 다르거나, 구성(Dev38·30:8·holdout 없음)이 어긋남."""


@dataclass(frozen=True)
class RouteItem:
    query_id: str
    source_dataset: str
    query_type: str
    query: str
    route: str
    confidence: str
    ambiguity_note: str | None


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_lf(path: Path) -> str:
    """줄바꿈을 LF로 정규화한 해시 (Windows autocrlf 체크아웃과 git blob 내용을 같은 값으로)."""
    return sha256_bytes(Path(path).read_bytes().replace(b"\r\n", b"\n"))


def content_v1_dev(path: Path) -> dict[str, dict]:
    """Content v1의 dev 행만 {query_id: {query, query_type}}. holdout 행은 split 외의 필드를 읽지 않습니다."""
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    out = {}
    for row in doc["queries"]:
        if row.get("split") != "dev":
            continue
        out[row["query_id"]] = {"query": row["query"], "query_type": row["query_type"]}
    return out


def gold_v2_dev(path: Path) -> dict[str, dict]:
    from rag_step1.gold import load_dev_gold  # holdout 행은 파싱하지 않음
    return {q.query_id: {"query": q.query, "query_type": q.query_type} for q in load_dev_gold(Path(path)).queries}


def dev_rows_digest(rows: dict[str, dict]) -> str:
    """Dev 행의 정규화된 내용(query_id·query·query_type)만으로 만든 해시. 파일의 다른 부분(holdout 등)과 무관."""
    canon = [[qid, rows[qid]["query"], rows[qid]["query_type"]] for qid in sorted(rows)]
    return sha256_bytes(json.dumps(canon, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def load_dev38(labels_path: Path = LABELS_PATH, gold_xlsx: Path = GOLD_XLSX,
               content_json: Path = CONTENT_JSON) -> tuple[list[RouteItem], dict]:
    """(문항 목록, 라벨 파일 메타데이터 + ``source_check``). 어떤 불일치든 DatasetMismatch.

    - Gold v2 워크북: 파일 sha256이 라벨 파일 기록과 같아야 합니다(변경 없음).
    - Content v1: Dev 행만 판정 대상입니다. 파일 전체 해시가 라벨 파일 기록(생성 당시 출처)과 달라도, Dev 8행의
      query_id·질문 원문·query_type이 라벨 파일과 **완전히 같으면** 통과하고 차이를 ``source_check``에 남깁니다.
      Dev 행이 하나라도 다르거나 빠지거나 늘면 실패합니다(아래 행별 대조). holdout 행은 읽지 않습니다.
    """
    meta = json.loads(Path(labels_path).read_text(encoding="utf-8"))
    rows = meta.get("labels") or []
    src = meta.get("sources", {})
    if src.get("gold_v2", {}).get("sha256") != sha256_bytes(Path(gold_xlsx).read_bytes()):
        raise DatasetMismatch("Gold v2 workbook sha256 differs from the label file")
    originals = {"gold_v2": gold_v2_dev(gold_xlsx), "content_v1": content_v1_dev(content_json)}
    snapshot_sha, current_sha = src.get("content_v1", {}).get("sha256"), sha256_lf(content_json)

    ids = [r.get("query_id") for r in rows]
    if len(ids) != len(set(ids)):
        raise DatasetMismatch("duplicate query_id in label file")
    if set(ids) & (GOLD_V2_HOLDOUT_IDS | CONTENT_V1_HOLDOUT_IDS):
        raise DatasetMismatch("holdout query_id in label file")
    items = []
    for r in rows:
        source = r.get("source_dataset")
        if source not in originals or r.get("split") != "dev":
            raise DatasetMismatch(f"{r.get('query_id')}: unknown source or non-dev split")
        orig = originals[source].get(r["query_id"])
        if orig is None:
            raise DatasetMismatch(f"{r['query_id']}: not a dev row of {source}")
        if r.get("query") != orig["query"] or r.get("query_type") != orig["query_type"]:
            raise DatasetMismatch(f"{r['query_id']}: query text/type differs from {source}")
        if r.get("route") not in LABELS:
            raise DatasetMismatch(f"{r['query_id']}: route must be one of {LABELS}")
        items.append(RouteItem(r["query_id"], source, r["query_type"], r["query"], r["route"],
                               r.get("confidence"), r.get("ambiguity_note")))
    for source, n in EXPECTED_SOURCES.items():
        if set(originals[source]) != {i.query_id for i in items if i.source_dataset == source} or \
                len(originals[source]) != n:
            raise DatasetMismatch(f"{source}: label file must cover exactly its {n} dev rows")
    counts = {lab: sum(i.route == lab for i in items) for lab in LABELS}
    if counts != EXPECTED_COUNTS:
        raise DatasetMismatch(f"route counts {counts} != {EXPECTED_COUNTS}")
    labelled_dev = {i.query_id: {"query": i.query, "query_type": i.query_type}
                    for i in items if i.source_dataset == "content_v1"}
    digest = dev_rows_digest(labelled_dev)
    if digest != dev_rows_digest(originals["content_v1"]):  # belt and braces after the row-by-row checks
        raise DatasetMismatch("Content v1 dev rows differ from the label snapshot")
    meta = dict(meta, source_check={"content_v1": {
        "snapshot_sha256_lf": snapshot_sha, "current_sha256_lf": current_sha,
        "file_matches_snapshot": snapshot_sha == current_sha, "dev_rows_digest": digest, "dev_rows_match": True}})
    return items, meta
