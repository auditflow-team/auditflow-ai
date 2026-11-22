"""Final-only adapters; ranking and Action Item rules are reused, never retuned.

Importing this module does not read a workbook, connect to a DB, or load a model.
Development tests use generated fixtures, not final questions or Holdout22.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
import gc
import hashlib
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
import uuid

ROOT = Path(__file__).resolve().parents[2]
CODE_COMMIT = "754289434986b7e7dfc4d5a32ee89f139d137f17"
DATA_COMMIT = "f7b82267e35c522c9e046f5f5f4ef921f1e438ed"
DATA_PATH = "backend/dummy_data/gold_final_v1/AuditFlow_AI_GoldSet_final_G061_G110.xlsx"
DATA_SHA256 = "c9328cf3ab1c0cbc3681dee0bd9c715c7f766fffb3765a9692afab1bc92d85d2"
OLD_SEAL = "be1ed7a699b61345be6d68d0be3a7b6ee2a38b71fdca868f94e5e17a583274c7"
IDS = tuple(f"G{i:03d}" for i in range(61, 111))
FIXED_AUDITOR_ID = str(uuid.uuid5(uuid.NAMESPACE_URL, "auditflow/final-v1/secondary/auditor"))
FIXED_SESSION_ID = str(uuid.uuid5(uuid.NAMESPACE_URL, "auditflow/final-v1/secondary/session"))
SCOPE_FIELDS = ("product_code", "lot_code", "change_number")
EXPECTED_CORPUS = {
    "documents": 109, "chunks": 1393,
    "input_fingerprint": "b45693100469da8eb3c92b3ebb4d04d20ec01a7ed0b919cbf5fc43a1acad5e8e",
    "doc_versions_sha256": "84a7c57ce3869a1d47f15892c3cf36e0f1df80d3dd1596f38df39c45736441f2",
}
BASE_FILES = (
    "backend/app/action_items/extraction.py", "backend/app/action_items/request_text.py",
    "backend/app/action_items/gate.py", "backend/app/action_items/identifiers.py",
    "backend/app/action_items/openai_client.py", "backend/app/master_data.py",
    "ai/rag_step2/retriever.py", "ai/rag_step2/ranking.py", "ai/rag_step2/scope.py",
    "ai/rag_step2/corpus.py", "ai/rag_step2/tokenizer.py", "ai/rag_step1/embedding.py",
)


class GateError(ValueError):
    """Prerequisite failed; do not rank or call an external provider."""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_once(path: Path, value) -> None:
    """Exclusive creation: never replace a report, receipt, input, or partial run."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(canonical(value) + b"\n")


def parse_final_records(records: list[dict], expected_ids=IDS) -> list[dict]:
    rows = []
    for record in records:
        if record.get("split") != "final":
            continue
        if record.get("source_dataset") != "final_v1":
            raise GateError("Unexpected final source_dataset")
        qid, query = record.get("query_id"), record.get("query")
        if qid not in expected_ids or not isinstance(query, str) or not query.strip():
            raise GateError("Unexpected final ID or missing query")
        def ids(key):
            return sorted({x.strip() for x in str(record.get(key) or "").split("|") if x.strip()})
        filters = record.get("metadata_filters") or "{}"
        filters = json.loads(filters) if isinstance(filters, str) else filters
        if not isinstance(filters, dict):
            raise GateError("Gold Scope must be an object")
        rel, hn = ids("relevant_doc_ids"), ids("hard_negative_doc_ids")
        if not rel or set(rel) & set(hn):
            raise GateError("Missing or overlapping evaluation labels")
        rows.append({"question_id": qid, "query": query, "relevant": rel,
                     "hard_negatives": hn, "gold_filters": filters})
    if len(rows) != len(expected_ids) or {r["question_id"] for r in rows} != set(expected_ids):
        raise GateError("Final IDs must occur exactly once; no exclusions")
    return sorted(rows, key=lambda r: r["question_id"])


def load_final(path: Path) -> list[dict]:
    if sha(path.read_bytes()) != DATA_SHA256:
        raise GateError("Authorized final workbook byte hash mismatch")
    from openpyxl import load_workbook
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        # The authorized file has only this sheet. Never traverse another dataset/sheet.
        if book.sheetnames != ["Gold Set"]:
            raise GateError("Unexpected workbook sheets")
        values = iter(book["Gold Set"].values)
        header = next(values)
        allowed = {"query_id", "query", "split", "source_dataset", "metadata_filters",
                   "relevant_doc_ids", "hard_negative_doc_ids"}
        positions = {key: header.index(key) for key in allowed}
        records = [{key: row[ix] for key, ix in positions.items()} for row in values if any(row)]
        return parse_final_records(records)
    finally:
        book.close()


def validate_raw_source(source: dict, expected_ids=IDS) -> list[dict]:
    """Separate allowlisted boundary. No Gold fields can reach extraction."""
    if set(source) != {"provenance", "records"}:
        raise GateError("Raw source envelope must contain only provenance and records")
    proof = source["provenance"]
    required = {"source_commit", "source_path", "source_sha256", "raw_text_contract_evidence"}
    if set(proof) != required or not all(isinstance(proof[k], str) and proof[k].strip() for k in required):
        raise GateError("Raw request provenance/evidence is required")
    records = source["records"]
    if not isinstance(records, list) or any(set(r) != {"question_id", "raw_text"} for r in records):
        raise GateError("Only question_id and raw_text are accepted; Gold fields forbidden")
    if len(records) != len(expected_ids) or {r["question_id"] for r in records} != set(expected_ids):
        raise GateError("Raw request IDs must occur exactly once")
    if any(not isinstance(r["raw_text"], str) or not r["raw_text"].strip() for r in records):
        raise GateError("Missing raw request text")
    return sorted(records, key=lambda r: r["question_id"])


def isolate_raw_queries(path: Path) -> dict:
    """Read only the two approved columns; never load label/Scope/evidence cells."""
    if sha(path.read_bytes()) != DATA_SHA256:
        raise GateError("Authorized final workbook byte hash mismatch")
    from openpyxl import load_workbook
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        if book.sheetnames != ["Gold Set"]:
            raise GateError("Unexpected workbook sheets")
        sheet = book["Gold Set"]
        header = next(sheet.iter_rows(max_row=1, max_col=2, values_only=True))
        if tuple(header) != ("query_id", "query"):
            raise GateError("Approved raw columns must be the first two workbook columns")
        records = [{"question_id": qid, "raw_text": text} for qid, text in
                   sheet.iter_rows(min_row=2, max_col=2, values_only=True) if qid is not None]
        if [r["question_id"] for r in records] != list(IDS):
            raise GateError("Raw workbook order must be exactly G061..G110")
        source = {"provenance": {"source_commit": DATA_COMMIT, "source_path": DATA_PATH,
                  "source_sha256": DATA_SHA256,
                  "raw_text_contract_evidence": "User STEP 3 reports Yerim confirmation: each unchanged query is one audit request original; prereg A9"},
                  "records": records}
        validate_raw_source(source)
        return source
    finally:
        book.close()


def systemic_api_error(exc):
    """SDK errors can be wrapped by the unchanged operational ExtractionError."""
    names = {"AuthenticationError", "PermissionDeniedError", "NotFoundError", "RateLimitError",
             "APIConnectionError", "APITimeoutError", "BadRequestError", "InternalServerError"}
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if type(exc).__name__ in names:
            return type(exc).__name__
        exc = exc.__cause__ or exc.__context__
    return None


def tracing_disabled(env=None):
    env = os.environ if env is None else env
    for key in ("LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING", "LANGSMITH_TRACING", "OTEL_SDK_DISABLED"):
        value = str(env.get(key, "")).lower()
        if key == "OTEL_SDK_DISABLED":
            if value != "true":
                raise GateError("OTEL_SDK_DISABLED must be true")
        elif value not in ("", "false", "0"):
            raise GateError(f"External tracing must be disabled: {key}")
    if env.get("OPENAI_BASE_URL") or env.get("OPENAI_API_BASE"):
        raise GateError("Custom external API endpoints are not allowed")


def freeze_inputs(source: dict, llm, expected_ids=IDS, *, auditor_id=FIXED_AUDITOR_ID,
                  session_id=FIXED_SESSION_ID, on_question=None) -> dict:
    from app.action_items.extraction import PROMPT_VERSION, extract_action_items
    from app.action_items.request_text import METHOD_VERSION, build_request_texts
    from app.action_items.gate import check_confirmable, check_searchable
    raw = validate_raw_source(source, expected_ids)
    # Metadata only: no DB/API receives these IDs; every request shares the same values.
    uuid.UUID(auditor_id)
    uuid.UUID(session_id)
    started_at, stop_reason = utc(), None
    questions, output = [], []
    for record in raw:
        qid, text = record["question_id"], record["raw_text"]
        q = {"question_id": qid, "query": text, "raw_text_sha256": sha(text.encode()),
             "auditor_id": auditor_id, "audit_session_id": session_id, "action_item_ids": [],
             "action_item_count": None, "request_text": None, "gate_results": [],
             "started_at": utc(), "execution_attempted": False, "model_call_count": 0,
             "success": None, "failure_reasons": []}
        items_for_question = []
        before = len(getattr(llm, "response_metadata", []))
        if stop_reason:
            q.update(status="NOT_EXECUTED", outcome="NOT_EXECUTED", not_executed_reason=stop_reason)
        else:
            q.update(execution_attempted=True, model_call_count=1)
            try:
                # The unchanged operational function receives only the approved original string.
                result = extract_action_items(text, llm)
                texts = build_request_texts(text, result.items)
                for index, (item, rt) in enumerate(zip(result.items, texts), 1):
                    aid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"auditflow/final-v1/{qid}/{q['raw_text_sha256']}/{index}"))
                    value = asdict(item)
                    proxy = SimpleNamespace(**value, request_text=rt.text)
                    confirm, search = check_confirmable(proxy), check_searchable(proxy)
                    status = "READY" if search.ok and confirm.ok else "GATE_BLOCKED"
                    out = {"question_id": qid, "action_item_id": aid, "ordinal": index,
                           "auditor_id": auditor_id, "audit_session_id": session_id,
                           **value, "scope": {f: value[f] for f in SCOPE_FIELDS},
                           "request_text": rt.text, "request_text_method": METHOD_VERSION,
                           "request_text_reason": rt.reason, "status": status,
                           "confirm_findings": [f.as_dict() for f in confirm.findings],
                           "search_findings": [f.as_dict() for f in search.findings]}
                    q["action_item_ids"].append(aid)
                    items_for_question.append(out)
                    q["gate_results"].append({"action_item_id": aid,
                                              "confirm_blocking": not confirm.ok, "search_blocking": not search.ok})
                output.extend(items_for_question)
                count = len(result.items)
                reasons = []
                if count == 0:
                    reasons.append("ZERO_ACTION_ITEMS")
                elif count > 1:
                    reasons.append("MULTIPLE_ACTION_ITEMS")
                if any(i["status"] != "READY" for i in items_for_question):
                    reasons.append("GATE_BLOCKING")
                if count and any(not (i["request_text"] or "").strip() for i in items_for_question):
                    reasons.append("REQUEST_TEXT_MISSING")
                success = count == 1 and not reasons
                q.update(status="EXTRACTED" if count else "NO_ACTION_ITEMS", action_item_count=count,
                         corrections=result.corrections, success=success,
                         outcome="SUCCESS" if success else "FAILED", failure_reasons=reasons,
                         request_text=items_for_question[0]["request_text"] if count == 1 else None)
            except Exception as exc:
                q.update(status="EXTRACTION_FAILED", outcome="FAILED", success=False,
                         error_type=type(exc).__name__, failure_reasons=["MODEL_OR_PARSE_FAILURE"])
                api_error = systemic_api_error(exc)
                if api_error:
                    q["api_error_type"] = api_error
                    stop_reason = "RUN_STOPPED_" + api_error
        q["model_responses"] = list(getattr(llm, "response_metadata", []))[before:]
        q["snapshot_status"] = (q["model_responses"][-1].get("snapshot_status", "NOT_PROVIDED")
                                if q["model_responses"] else "NOT_PROVIDED")
        q["completed_at"] = utc()
        questions.append(q)
        if on_question:
            on_question(q, items_for_question)
    failures = Counter(reason for q in questions for reason in q["failure_reasons"])
    responses = list(getattr(llm, "response_metadata", []))
    usage = {key: sum((r.get("usage") or {}).get(key, 0) or 0 for r in responses)
             for key in ("prompt_tokens", "completion_tokens", "cached_input_tokens")}
    estimated_cost = ((usage["prompt_tokens"] - usage["cached_input_tokens"]) * .75 +
                      usage["cached_input_tokens"] * .075 + usage["completion_tokens"] * 4.50) / 1_000_000
    return {"schema_version": "final-action-inputs-v2", "generated_at": utc(), "started_at": started_at,
            "code_commit": CODE_COMMIT, "data_commit": DATA_COMMIT,
            "source_sha256": sha(canonical(source)), "provenance": source["provenance"],
            "fixed_context": {"auditor_id": auditor_id, "audit_session_id": session_id,
                              "purpose": "evaluation metadata only; no shared DB writes"},
            "model": llm.model, "model_responses": responses,
            "prompt_version": PROMPT_VERSION, "METHOD_VERSION": METHOD_VERSION,
            "questions": questions, "action_items": output,
            "summary": {"total": len(questions), "attempted": sum(q["execution_attempted"] for q in questions),
                        "success": sum(q["success"] is True for q in questions),
                        "failed": sum(q["success"] is False for q in questions),
                        "not_executed": sum(not q["execution_attempted"] for q in questions),
                        "failure_type_counts": dict(sorted(failures.items()))},
            "usage": usage, "estimated_cost_usd": round(estimated_cost, 8),
            "pricing": {"input_per_million_usd": .75, "cached_input_per_million_usd": .075,
                        "output_per_million_usd": 4.50, "verified_date": "2026-11-13",
                        "source": "https://developers.openai.com/api/docs/models/gpt-5.4-mini"},
            "question_metrics": None, "question_aggregation": "STEP3_EXACTLY_ONE_ACTION_ITEM",
            "success_contract": ["action_item_count == 1", "no BLOCKING gate", "request_text exists"],
            "stop_reason": stop_reason, "holdout22_used": False}


def rank_inputs(retriever, query: str, scope) -> dict:
    """Exactly E16 A.base input and representative chunk selection; no labels."""
    from rag_gold_v2 import ce5, fusion
    doc_of = lambda p: retriever.corpus.chunks[p].document.doc_key
    lists = ce5.doc_lists(retriever, query, scope, doc_of)
    best = fusion.best_rank_position(lists)
    ranked = retriever.rank_chunks(query, "hybrid_doc", scope, 50)
    ranking = [doc_of(p) for p, _ in ranked]
    if any(best[doc_of(p)][1] != p for p, _ in ranked[:10]):
        raise GateError("Representative chunk differs from E16")
    return {"ranking": ranking, "best": best,
            "list_rank": {r: {d: i + 1 for i, (d, _, _) in enumerate(lists[r])} for r in lists},
            "bm_docs": [d for d, _, _ in lists["bm25"]],
            "de_docs": [d for d, _, _ in lists["dense"]]}


def finish_cell(base: dict, scores: list[float], labels: dict, documents: dict, gold_scope) -> dict:
    from rag_gold_v2 import ce5, cerrf
    from rag_gold_v2.__main__ import query_metrics
    import math
    ranking, top = base["ranking"], base["ranking"][:10]
    if len(scores) != len(top) or not all(math.isfinite(x) for x in scores):
        raise GateError("Invalid cross-encoder scores")
    cr = cerrf.ce_ranks(top, dict(zip(top, scores)))
    final = cerrf.cerrf_order(ce5.cerrf_rows(ranking, base["list_rank"]), cr)
    rel, hn = labels["relevant"], labels["hard_negatives"]
    hn_scope = [d for d in hn if gold_scope.allows(documents[d])]
    def metric(order):
        m = query_metrics(order, rel, hn, hn_scope, base["bm_docs"], base["de_docs"])
        m.pop("failures", None)
        m["ranking"] = order
        m["top5"] = [d + ("*" if d in rel else "!" if d in hn else "") for d in order[:5]]
        m["hn_above_first_relevant"] = ce5.F.hn_above_first_relevant(order, rel, hn)
        return m
    ce = [{"doc": d, "base_rank": i + 1, "bm25_rank": base["list_rank"]["bm25"].get(d),
           "dense_rank": base["list_rank"]["dense"].get(d), "ce_score": round(scores[i], 6),
           "ce_rank": cr[d], "cerrf_rank": final.index(d) + 1} for i, d in enumerate(top)]
    common = {"ce_input_recall@10": len(set(top) & set(rel)) / len(rel), "top10_set": sorted(top)}
    return {"A": {**common, "base": metric(ranking)},
            "B": {**common, "base": metric(ranking), "cerrf": metric(final), "ce": ce}}


def primary_report(rows, search, documents) -> dict:
    """search(query, Scope) is the only ranking boundary; labels stay outside it."""
    from rag_step2.scope import UNRESTRICTED, scope_from_gold
    pq = {}
    for row in rows:
        gs, excluded = scope_from_gold(tuple(row["gold_filters"].items()))
        entry = {"query": row["query"], "relevant": row["relevant"], "hard_negatives": row["hard_negatives"],
                 "gold_scope": gs.as_dict(), "excluded_gold_filter_keys": list(excluded)}
        for name, scope in (("off", UNRESTRICTED), ("on", gs)):
            base, scores = search(row["query"], scope)
            entry[name] = finish_cell(base, scores, row, documents, gs)
        pq[row["question_id"]] = entry
    return {"schema_version": "e16-final-primary-v1", "generated_at": utc(), "per_query": {"final": pq},
            "summary": summarize(pq, ("off", "on")), "holdout_used": False,
            "holdout22_used": False, "db_writes": False, "re_embedded": False}


def summarize(pq, scopes):
    import statistics
    out = {}
    for scope in scopes:
        metrics = {}
        for arm, variant in (("A", "base"), ("B", "cerrf")):
            cells = [row[scope][arm][variant] for row in pq.values()]
            metrics[f"{arm}.{variant}"] = {k: round(statistics.fmean(c[k] for c in cells), 4)
                for k in ("recall@5", "mrr@5", "ndcg@5", "recall@10", "mrr@10", "ndcg@10")}
            metrics[f"{arm}.{variant}"]["hn_all@5_total"] = sum(c["hn_all@5"] for c in cells)
        out[scope] = {"metrics": metrics}
    return {"final": out}


def secondary_report(inputs, gold_rows, search, documents):
    """Action Item cells only. Never invent question aggregation or failure scores."""
    from rag_step2.scope import Scope, scope_from_gold
    gold = {r["question_id"]: r for r in gold_rows}
    pq = {}
    questions = [dict(q) for q in inputs["questions"]]
    for item in inputs["action_items"]:
        qid, aid = item["question_id"], item["action_item_id"]
        row = {"question_id": qid, "action_item_id": aid, "query": item["request_text"],
               "gold_query": gold[qid]["query"], "scope": item["scope"], "status": item["status"],
               "relevant": gold[qid]["relevant"], "hard_negatives": gold[qid]["hard_negatives"]}
        if item["status"] == "READY":
            base, scores = search(item["request_text"], Scope(**item["scope"]))
            gs = scope_from_gold(tuple(gold[qid]["gold_filters"].items()))[0]
            row["extracted"] = finish_cell(base, scores, gold[qid], documents, gs)
        else:
            row.update(extracted=None, failure_reasons=item["search_findings"] + item["confirm_findings"])
        pq[aid] = row
    return {"schema_version": "e16-final-secondary-action-v1", "generated_at": utc(),
            "per_query": {"secondary_action_items": pq}, "questions": questions,
            "question_metrics": None, "question_aggregation": "UNRESOLVED",
            "failure_metric_policy": "UNRESOLVED_NO_QUESTION_SCORES", "holdout22_used": False,
            "primary_adoption_eligible": False}


def corpus_fingerprint(corpus):
    import numpy as np
    from rag_gold_v2.exp_c import input_fingerprint, doc_versions_fingerprint
    docs = {c.document.doc_key: c.document for c in corpus.chunks}
    return {"documents": len(docs), "chunks": len(corpus.chunks), "model_tag": corpus.model_tag,
            "chunker_version": corpus.chunker_version,
            "input_fingerprint": input_fingerprint((c.document.doc_key, c.chunk_index, c.index_text) for c in corpus.chunks),
            "doc_versions_sha256": doc_versions_fingerprint(docs),
            "vectors_sha256": sha(np.asarray(corpus.vectors, dtype="<f4").tobytes()),
            "scope_metadata_sha256": sha(canonical([[k, {f: getattr(d, f) for f in SCOPE_FIELDS}] for k, d in sorted(docs.items())]))}


def check_corpus(fp):
    from rag_service.compat import STEP1_MODEL_TAG
    if any(fp.get(k) != v for k, v in EXPECTED_CORPUS.items()):
        raise GateError("Current corpus differs from E16")
    if fp["model_tag"] != STEP1_MODEL_TAG or fp["chunker_version"] != "structure-v1-800":
        raise GateError("Unexpected stored model tag or chunker")


def verify_base_code():
    for file in BASE_FILES:
        b = subprocess.check_output(["git", "show", f"{CODE_COMMIT}:{file}"], cwd=ROOT)
        # Git worktrees may use CRLF. Normalize source line endings only, never dataset bytes.
        if b.replace(b"\r\n", b"\n") != (ROOT / file).read_bytes().replace(b"\r\n", b"\n"):
            raise GateError(f"Frozen operational/ranking code changed: {file}")


def implementation_hashes():
    files = sorted(set(BASE_FILES) | {str(p.relative_to(ROOT)).replace("\\", "/")
        for p in (ROOT / "ai/rag_gold_v2").glob("*.py")})
    return {f: sha((ROOT / f).read_bytes()) for f in files}


def freeze_config(path):
    verify_base_code()
    write_once(path, {"version": "final-v1-adapter-config-v1", "code_commit": CODE_COMMIT,
        "data_commit": DATA_COMMIT, "data_sha256": DATA_SHA256, "previous_seal_sha256": OLD_SEAL,
        "code_sha256": implementation_hashes(), "expected_corpus": EXPECTED_CORPUS,
        "preregistration_sha256": {p: sha((ROOT / p).read_bytes()) for p in (
            "reports/rag/prereg/final-v1-prereg.md", "reports/rag/prereg/final-v1-prereg-addendum.md")},
        "B0": "E16 A.base", "B2": "E16 B.cerrf", "top_n": 10, "depth": 50,
        "rrf_k": 60, "bm25": {"k1": 1.2, "b": 0.75},
        "secondary_question_aggregation": "STEP3_EXACTLY_ONE_ACTION_ITEM",
        "secondary_success_contract": ["action_item_count == 1", "no BLOCKING gate", "request_text exists"],
        "fixed_auditor_id": FIXED_AUDITOR_ID, "fixed_session_id": FIXED_SESSION_ID,
        "holdout22_used": False})


def validate_execution(args):
    tracing_disabled()
    verify_base_code()
    config = json.loads(args.config.read_bytes())
    if sha(args.config.read_bytes()) != args.config_sha256 or config["code_sha256"] != implementation_hashes():
        raise GateError("Frozen config/code hash mismatch")
    if subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT).strip():
        raise GateError("Commit preregistration and implementation before execution")
    receipt = json.loads(args.readiness.read_bytes())
    required = ("preregistration_committed", "development_validation_passed", "security_verified")
    if getattr(args, "command", "primary") != "extract":
        required += ("gpu_session_isolated", "corpus_verified")
    if any(receipt.get(k) is not True for k in required):
        raise GateError("Readiness conditions are not satisfied")
    runtime = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if receipt.get("runtime_commit") != runtime or receipt.get("config_sha256") != args.config_sha256:
        raise GateError("Readiness is not bound to this commit/config")
    return {"runtime_commit": runtime, "code_commit": CODE_COMMIT, "data_commit": DATA_COMMIT,
            "data_sha256": DATA_SHA256, "config_sha256": args.config_sha256,
            "readiness_sha256": sha(args.readiness.read_bytes())}


def load_readonly_database():
    from rag_step2.corpus import load_corpus, read_only_engine
    from rag_service.compat import STEP1_MODEL_TAG
    from sqlalchemy import text
    from sqlalchemy.engine import make_url
    url = os.environ.get("RAG_STRUCTURE_DATABASE_URL")
    if not url:
        raise GateError("RAG_STRUCTURE_DATABASE_URL missing; never substitute application DB")
    # Bound connection attempts; credentials stay in process memory and never enter reports.
    url = make_url(url).update_query_dict({"connect_timeout": "5"}).render_as_string(hide_password=False)
    engine = read_only_engine(url, "structure")
    try:
        with engine.connect() as conn:
            if conn.execute(text("SHOW transaction_read_only")).scalar_one() != "on":
                raise GateError("Database is not read-only")
            meta = {"database": conn.execute(text("SELECT current_database()")).scalar_one(),
                    "postgresql_version": conn.execute(text("SHOW server_version")).scalar_one(),
                    "pgvector_version": conn.execute(text("SELECT extversion FROM pg_extension WHERE extname='vector'")).scalar_one()}
    finally:
        engine.dispose()
    corpus = load_corpus(url, "structure", STEP1_MODEL_TAG)
    fp = corpus_fingerprint(corpus)
    check_corpus(fp)
    return corpus, {**fp, **meta}


def local_search_batch(corpus, requests, cache):
    """Sequential BGE then CE on CUDA, identical E16 settings; no external APIs."""
    import numpy as np
    import torch
    from rag_gold_v2.__main__ import TorchEncoder
    from rag_gold_v2 import cerrf, ce5
    from rag_step1.embedding import PINNED_REVISION
    from rag_step2.retriever import Retriever
    from rag_service.compat import CorpusConfig, check_compatibility
    from sentence_transformers import CrossEncoder
    if os.environ.get("HF_HUB_OFFLINE") != "1":
        raise GateError("HF_HUB_OFFLINE=1 required")
    if not torch.cuda.is_available() or torch.cuda.mem_get_info()[0] < 3500 * 2**20:
        raise GateError("CUDA with sufficient free VRAM required; no CPU fallback")
    resource_log = []
    ce5.preflight("bge", resource_log)
    encoder = TorchEncoder(PINNED_REVISION, "cuda", str(cache))
    compat = check_compatibility(CorpusConfig(corpus.model_tag, corpus.chunker_version), encoder, corpus)
    vectors = {q: encoder.encode_query(q) for q in dict.fromkeys(q for q, _ in requests)}
    retriever = Retriever(corpus, lambda q: vectors[q])
    bases = [rank_inputs(retriever, q, scope) for q, scope in requests]
    del retriever, encoder
    gc.collect()
    torch.cuda.empty_cache()
    ce5.preflight("ce", resource_log)
    ce = CrossEncoder(cerrf.RERANKER_ID, revision=cerrf.RERANKER_REVISION, device="cuda",
                      max_length=cerrf.MAX_LENGTH, cache_folder=str(cache), local_files_only=True)
    ce.model.float()
    ce.model.eval()
    if next(ce.model.parameters()).dtype != torch.float32:
        raise GateError("Cross-encoder must be float32")
    outputs = []
    for (query, _), base in zip(requests, bases):
        top = base["ranking"][:10]
        chunks = [corpus.chunks[base["best"][d][1]] for d in top]
        pairs = [(query, c.document.title + "\n" + c.text) for c in chunks]
        scores = [] if not pairs else np.asarray(ce.predict(pairs, batch_size=cerrf.BATCH_SIZE,
                    show_progress_bar=False, convert_to_numpy=True)).reshape(-1).astype(float).tolist()
        outputs.append((base, scores))
    del ce
    gc.collect()
    torch.cuda.empty_cache()
    return outputs, {"min_cosine": compat.min_cosine, "threshold": compat.threshold, "preflight": resource_log}


class SnapshotLLM:
    """Reuse operational parse implementation while retaining SDK response metadata."""
    def __init__(self):
        from app.action_items.openai_client import OpenAIStructuredLLM
        from rag_service.external_policy import quiet_client_loggers
        quiet_client_loggers()
        self.delegate = OpenAIStructuredLLM(model="gpt-5.4-mini")
        self.model = self.delegate.model
        self.response_metadata = []
        original = self.delegate._client.beta.chat.completions.parse
        def capture(*args, **kwargs):
            response = original(*args, **kwargs)
            model = getattr(response, "model", None)
            usage = getattr(response, "usage", None)
            cached = getattr(getattr(usage, "prompt_tokens_details", None), "cached_tokens", 0)
            self.response_metadata.append({"model": model, "response_id": getattr(response, "id", None),
                "created": getattr(response, "created", None), "received_at": utc(),
                "snapshot_status": "DATED_MODEL_ID_RETURNED" if model and __import__('re').search(r"\d{4}-\d{2}-\d{2}$", model) else "MODEL_ID_ONLY" if model else "NOT_PROVIDED",
                "system_fingerprint": getattr(response, "system_fingerprint", None),
                "usage": {"prompt_tokens": getattr(usage, "prompt_tokens", 0) or 0,
                          "completion_tokens": getattr(usage, "completion_tokens", 0) or 0,
                          "cached_input_tokens": cached or 0}})
            return response
        self.delegate._client.beta.chat.completions.parse = capture
        # Avoid unrecorded automatic retries on the one-time input generation path.
        self.delegate._client.max_retries = 0

    def parse(self, system, user, schema):
        return self.delegate.parse(system, user, schema)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    freeze = sub.add_parser("freeze")
    freeze.add_argument("--out", type=Path, required=True)
    pre = sub.add_parser("preflight")
    pre.add_argument("--out", type=Path, required=True)
    for name in ("primary", "extract", "secondary"):
        p = sub.add_parser(name)
        for flag in ("config", "readiness", "out"):
            p.add_argument("--" + flag, type=Path, required=True)
        p.add_argument("--config-sha256", required=True)
        if name == "extract":
            p.add_argument("--raw-source", type=Path, required=True)
        else:
            p.add_argument("--gold", type=Path, required=True)
            p.add_argument("--cache", type=Path, required=True)
        if name == "secondary":
            p.add_argument("--inputs", type=Path, required=True)
            p.add_argument("--inputs-sha256", required=True)
            p.add_argument("--a5", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "freeze":
        freeze_config(args.out)
        print(sha(args.out.read_bytes()))
        return
    if args.command == "preflight":
        tracing_disabled()
        _, fp = load_readonly_database()
        write_once(args.out, {"checked_at": utc(), "corpus": fp, "db_writes": False})
        return
    provenance = validate_execution(args)
    if args.out.exists():
        raise GateError("Output already exists")
    if args.command == "extract":
        source = json.loads(args.raw_source.read_bytes())
        validate_raw_source(source)  # fail before receipt/API construction
        readiness = json.loads(args.readiness.read_bytes())
        if readiness.get("raw_source_contract_verified") is not True or readiness.get("raw_source_sha256") != sha(args.raw_source.read_bytes()):
            raise GateError("Verified raw request contract and exact source file hash are required")
        llm = SnapshotLLM()
        write_once(args.out.with_suffix(".started.json"), {**provenance, "started_at": utc(), "track": "extract",
                   "raw_source_sha256": sha(args.raw_source.read_bytes()),
                   "auditor_id": FIXED_AUDITOR_ID, "audit_session_id": FIXED_SESSION_ID})
        # Exclusive append journal preserves completed attempts if the process is interrupted.
        with args.out.with_suffix(".events.jsonl").open("x", encoding="utf-8", newline="\n") as journal:
            def record_question(question, items):
                journal.write(canonical({"question": question, "action_items": items}).decode() + "\n")
                journal.flush()
                os.fsync(journal.fileno())
                print(f"{question['question_id']} {question['outcome']}", flush=True)
            output = freeze_inputs(source, llm, on_question=record_question)
        output.update(provenance, raw_source_file_sha256=sha(args.raw_source.read_bytes()))
    else:
        rows = load_final(args.gold)
        corpus, fp = load_readonly_database()
        docs = {c.document.doc_key: c.document for c in corpus.chunks}
        if any(d not in docs for r in rows for d in r["relevant"] + r["hard_negatives"]):
            raise GateError("Evaluation label references unknown corpus document")
        from rag_step2.scope import Scope, UNRESTRICTED, scope_from_gold
        if args.command == "primary":
            requests = [(r["query"], sc) for r in rows for sc in (UNRESTRICTED, scope_from_gold(tuple(r["gold_filters"].items()))[0])]
        else:
            if sha(args.inputs.read_bytes()) != args.inputs_sha256:
                raise GateError("Frozen operational input hash mismatch")
            a5 = args.a5.read_text(encoding="utf-8")
            if "## A5." not in a5 or args.inputs_sha256 not in a5:
                raise GateError("A5 must record the exact frozen operational input hash")
            inputs = json.loads(args.inputs.read_bytes())
            if inputs.get("code_commit") != CODE_COMMIT or inputs.get("data_commit") != DATA_COMMIT:
                raise GateError("Input provenance mismatch")
            requests = [(i["request_text"], Scope(**i["scope"])) for i in inputs["action_items"] if i["status"] == "READY"]
        write_once(args.out.with_suffix(".started.json"), {**provenance, "started_at": utc(), "track": args.command})
        results, compat = local_search_batch(corpus, requests, args.cache)
        stream = iter(results)
        search = lambda query, scope: next(stream)
        output = primary_report(rows, search, docs) if args.command == "primary" else secondary_report(inputs, rows, search, docs)
        output.update(provenance, corpus=fp, compatibility=compat)
        if args.command == "secondary":
            output.update(inputs_sha256=args.inputs_sha256, a5_sha256=sha(args.a5.read_bytes()))
    write_once(args.out, output)
    print(sha(args.out.read_bytes()))


if __name__ == "__main__":
    try:
        main()
    except GateError as exc:
        raise SystemExit(f"BLOCKED: {exc}") from None
    except Exception as exc:
        # Database/SDK exceptions can contain credentials or payloads. Only type is public.
        raise SystemExit(f"FAILED: {type(exc).__name__}; no retry or output replacement performed") from None
