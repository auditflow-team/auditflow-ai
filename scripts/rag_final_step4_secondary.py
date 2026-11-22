"""STEP 4: secondary (operational-input) B0/B2 candidates, one-time generation.

SIMULATION / NOT FOR REGULATORY USE

Contract (prereg A4/A6, Yerim addendum A10):
- Input: frozen `action-item-inputs-recovery.json` (SHA-256 checked). No re-extraction, no API call.
- Search only questions with extraction success (exactly one Action Item, READY, request_text present).
  query = request_text, Scope = the single extracted Scope. Gold query/Scope/labels never enter search.
- Extraction failures stay in the file (question_id, gold_query, reasons) with search NOT_EXECUTED.
  No candidates are invented for them. Evaluation denominator is all 50 questions.
- Ranking is the unchanged E16 path used for the primary run: `final_candidates.local_search_batch`
  (B0 = A.base, B2 = B.cerrf) + `finish_cell`; read-only DB with corpus fingerprint check.

Why a wrapper instead of `final_candidates secondary`: that frozen path searches every READY Action
Item (it would search G078/G100 split items) and leaves failure aggregation UNRESOLVED; A10 fixed the
question-level rule. Ranking/metric functions are reused as-is; nothing in `ai/rag_gold_v2/` changes.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import uuid

from rag_gold_v2 import final_candidates as fc

ROOT = fc.ROOT
BASE = ROOT / "reports/rag/final-candidates"
INPUTS_SHA = "314cdb9cb3436d6b2547036d19067a4ae5dc038b164046a042d85bd6eb177f3a"
PREV_INPUTS_SHA = "3c101f27100a4331eb8d868465858e30be9fd0fe2bf94b7e846fff73fd12c819"
PRIMARY_SHA = "05d50c882b69ab32e59197c064897bedb269ec04f48cdc8e7c8b867b90fb7f58"
A10_PATH = "reports/rag/prereg/final-v1-prereg-addendum.md"
SET_KEY = "secondary"
CELL = "extracted"
METRIC_KEYS = ("recall@5", "mrr@5", "ndcg@5", "recall@10", "mrr@10", "ndcg@10")


def rel(path: Path) -> str:
    return str(path.resolve().relative_to(ROOT)).replace("\\", "/")


def load_db_url(env_file: Path) -> None:
    for line in env_file.read_text(encoding="utf-8-sig").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            if k.strip() == "RAG_STRUCTURE_DATABASE_URL":
                os.environ["RAG_STRUCTURE_DATABASE_URL"] = v.strip().strip('"').strip("'")
    if not os.environ.get("RAG_STRUCTURE_DATABASE_URL"):
        raise fc.GateError("RAG_STRUCTURE_DATABASE_URL missing")


def check_a10(path: Path, commit: str) -> dict:
    data = path.read_bytes()
    committed = subprocess.check_output(["git", "show", f"{commit}:{A10_PATH}"], cwd=ROOT)
    if data.replace(b"\r\n", b"\n") != committed.replace(b"\r\n", b"\n"):
        raise fc.GateError("A10 file differs from the named commit")
    text = data.decode("utf-8")
    section = text[text.find("## A10."):] if "## A10." in text else ""
    if not section or INPUTS_SHA not in section:
        raise fc.GateError("A10 must record the exact frozen secondary input hash")
    return {"commit": commit, "path": A10_PATH, "sha256": fc.sha(data), "a10_present": True,
            "input_sha256_recorded": True}


def plan(inputs: dict) -> list[dict]:
    """Question-level selection from the frozen input only (no Gold fields)."""
    items = {}
    for item in inputs["action_items"]:
        items.setdefault(item["question_id"], []).append(item)
    questions = inputs["questions"]
    if [q["question_id"] for q in questions] != list(fc.IDS):
        raise fc.GateError("Input must contain exactly G061..G110 in order")
    out = []
    for q in questions:
        qid, its = q["question_id"], items.get(q["question_id"], [])
        entry = {"question_id": qid, "gold_query": q["query"], "extraction_status": "SUCCESS" if q["success"] else "FAILED",
                 "extraction_failure_reasons": list(q["failure_reasons"]), "action_item_count": q["action_item_count"],
                 "items": its, "contract_failure": None}
        if q["success"] is True:
            if len(its) != 1:
                entry["contract_failure"] = "SCOPE_NOT_SINGLE_CELL"
            else:
                it = its[0]
                scope = it["scope"]
                if (it["status"] != "READY" or not (it["request_text"] or "").strip()
                        or it["request_text"] != q["request_text"] or set(scope) != set(fc.SCOPE_FIELDS)):
                    entry["contract_failure"] = "INPUT_CONTRACT_VIOLATION"
        out.append(entry)
    return out


def zero_cell():
    return {**{k: 0.0 for k in METRIC_KEYS}, "hn_all@5": 0}


def summary_all(pq: dict) -> dict:
    """A6/A10: failed questions count as no result (metrics 0, HN 0); denominator = all questions."""
    out = {}
    for arm, variant in (("A", "base"), ("B", "cerrf")):
        cells = [row[CELL][arm][variant] if row[CELL] else zero_cell() for row in pq.values()]
        m = {k: round(sum(c[k] for c in cells) / len(cells), 4) for k in METRIC_KEYS}
        m["hn_all@5_total"] = sum(c["hn_all@5"] for c in cells)
        out[f"{arm}.{variant}"] = m
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ("config", "readiness", "inputs", "a10", "gold", "cache", "out", "db-env-file"):
        p.add_argument("--" + flag, type=Path, required=True)
    p.add_argument("--config-sha256", required=True)
    p.add_argument("--inputs-sha256", required=True)
    p.add_argument("--a10-commit", required=True)
    args = p.parse_args(argv)
    args.command = "secondary"

    provenance = fc.validate_execution(args)  # tracing off, frozen code/config, clean tree, GPU/corpus readiness@HEAD
    if args.out.exists():
        raise fc.GateError("Output already exists")
    inputs_bytes = args.inputs.read_bytes()
    if args.inputs_sha256 != INPUTS_SHA or fc.sha(inputs_bytes) != INPUTS_SHA:
        raise fc.GateError("Frozen secondary input hash mismatch")
    if fc.sha((BASE / "secondary/action-item-inputs.json").read_bytes()) != PREV_INPUTS_SHA:
        raise fc.GateError("Previous STEP 3 record changed")
    if fc.sha((BASE / "primary/primary-candidates.json").read_bytes()) != PRIMARY_SHA:
        raise fc.GateError("Primary candidates changed")
    a10 = check_a10(args.a10, args.a10_commit)
    inputs = json.loads(inputs_bytes)
    if inputs.get("code_commit") != fc.CODE_COMMIT or inputs.get("data_commit") != fc.DATA_COMMIT:
        raise fc.GateError("Input provenance mismatch")
    entries = plan(inputs)
    run = [e for e in entries if e["extraction_status"] == "SUCCESS" and not e["contract_failure"]]
    run_ids = {e["question_id"] for e in run}
    # Search inputs are built from the frozen input file only (request_text + extracted Scope).
    from rag_step2.scope import Scope, scope_from_gold
    requests = [(e["items"][0]["request_text"], Scope(**e["items"][0]["scope"])) for e in run]

    load_db_url(args.db_env_file)
    gold_rows = {r["question_id"]: r for r in fc.load_final(args.gold)}  # labels: metrics only, after search
    corpus, fp = fc.load_readonly_database()
    docs = {c.document.doc_key: c.document for c in corpus.chunks}
    if any(d not in docs for r in gold_rows.values() for d in r["relevant"] + r["hard_negatives"]):
        raise fc.GateError("Evaluation label references unknown corpus document")
    config = json.loads(args.config.read_bytes())
    run_id = str(uuid.uuid4())
    runner = Path(__file__)
    fc.write_once(args.out.with_suffix(".started.json"), {
        **provenance, "started_at": fc.utc(), "track": "secondary-candidates", "run_id": run_id,
        "inputs_sha256": INPUTS_SHA, "a10": a10, "planned_search_questions": len(run),
        "runner": rel(runner), "runner_sha256": fc.sha(runner.read_bytes())})

    results, compat = fc.local_search_batch(corpus, requests, args.cache)
    if len(results) != len(run):
        raise fc.GateError("Search result count mismatch")
    stream = iter(results)
    pq = {}
    for e in entries:
        qid, g = e["question_id"], gold_rows[e["question_id"]]
        if g["query"] != e["gold_query"]:
            raise fc.GateError("Gold query differs from frozen input original")
        gs, excluded = scope_from_gold(tuple(g["gold_filters"].items()))
        row = {"question_id": qid, "gold_query": e["gold_query"], "relevant": g["relevant"],
               "hard_negatives": g["hard_negatives"], "extraction_status": e["extraction_status"],
               "extraction_failure_reasons": e["extraction_failure_reasons"],
               "action_item_count": e["action_item_count"],
               # Gold Scope is used only post-search for the hn_scope metric inside finish_cell.
               "gold_scope_metric_only": gs.as_dict(), "excluded_gold_filter_keys": list(excluded)}
        if qid in run_ids:
            it = e["items"][0]
            base, scores = next(stream)
            row.update(query=it["request_text"], request_text=it["request_text"], scope=it["scope"],
                       action_item_id=it["action_item_id"], search_status="EXECUTED",
                       candidate_status="CANDIDATES_PRESENT",
                       **{CELL: fc.finish_cell(base, scores, g, docs, gs)})
        else:
            reason = e["contract_failure"] or "EXTRACTION_FAILED"
            row.update(query=None, request_text=None, scope=None, action_item_id=None,
                       search_status="NOT_EXECUTED", not_executed_reason=reason,
                       candidate_status="NO_CANDIDATES", **{CELL: None},
                       extraction_action_items=[{"action_item_id": i["action_item_id"], "status": i["status"],
                                                 "scope": i["scope"], "request_text": i["request_text"]}
                                                for i in e["items"]])
        pq[qid] = row
    if next(stream, None) is not None:
        raise fc.GateError("Unconsumed search results")

    executed = {q: r for q, r in pq.items() if r["search_status"] == "EXECUTED"}
    output = {
        "schema_version": "e16-final-secondary-v2", "generated_at": fc.utc(), "run_id": run_id,
        "per_query": {SET_KEY: pq},
        "cell_layout": {"cell_key": CELL, "B0": f"{CELL}.B.base (== {CELL}.A.base, E16 A.base)",
                        "B2": f"{CELL}.B.cerrf (E16 B.cerrf)", "scope_cells": 1,
                        "primary_schema_difference": "primary rows have off/on cells; secondary has one extracted-Scope cell",
                        "not_executed_rows": f"{CELL}=null, search_status=NOT_EXECUTED"},
        "counts": {"questions": len(pq), "extraction_success": sum(e["extraction_status"] == "SUCCESS" for e in entries),
                   "extraction_failed": sum(e["extraction_status"] == "FAILED" for e in entries),
                   "input_contract_failures": sum(bool(e["contract_failure"]) for e in entries),
                   "search_executed_questions": len(executed), "search_not_executed_questions": len(pq) - len(executed),
                   "search_cells_executed": 2 * len(executed), "search_cells_not_executed": 2 * (len(pq) - len(executed))},
        "summary": {SET_KEY: {
            "all_questions_failures_zero": {"denominator": len(pq), "policy": "A6/A10: failures count as no result (metrics 0, HN 0)",
                                            "metrics": summary_all(pq)},
            "search_executed_only_reference": {"denominator": len(executed), "note": "reference only; not the final metric",
                                               "metrics": fc.summarize(executed, (CELL,))["final"][CELL]["metrics"]}}},
        "e16_config": {k: config[k] for k in ("B0", "B2", "top_n", "depth", "rrf_k", "bm25", "expected_corpus")},
        "config_file": rel(args.config), "inputs": rel(args.inputs), "inputs_sha256": INPUTS_SHA,
        "previous_inputs_sha256_unchanged": PREV_INPUTS_SHA, "primary_candidates_sha256_unchanged": PRIMARY_SHA,
        "a10": a10, "corpus": fp, "compatibility": compat,
        "input_model": {"requested": inputs["model"], "observed_snapshots": inputs.get("observed_model_snapshots"),
                        "prompt_version": inputs["prompt_version"], "METHOD_VERSION": inputs["METHOD_VERSION"]},
        "gold_inputs_to_search": [], "holdout22_used": False, "db_writes": False, "re_embedded": False,
        "external_api_calls": 0, "runner": rel(runner), "runner_sha256": fc.sha(runner.read_bytes())}
    output.update(provenance)
    fc.write_once(args.out, output)
    print(fc.sha(args.out.read_bytes()))


if __name__ == "__main__":
    try:
        main()
    except fc.GateError as exc:
        raise SystemExit(f"BLOCKED: {exc}") from None
    except Exception as exc:
        raise SystemExit(f"FAILED: {type(exc).__name__}; no retry or output replacement performed") from None
