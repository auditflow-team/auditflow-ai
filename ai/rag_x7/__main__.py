"""X7 STEP 2 — full-document pointwise LLM reranking PILOT (offline only; separate from the service).

  PYTHONPATH=ai;backend python -m rag_x7 freeze                                  # prompt/schema/rules hash
  PYTHONPATH=ai;backend HF_HUB_OFFLINE=1 python -m rag_x7 prepare --freeze-sha256 <hex>   # seed-select 3 queries, X4-a candidates, full texts
  <experiment venv> ai/rag_x7/estimate.py storage/rag/x7/pilot-inputs.json        # exact tokens / cost (tiktoken)
  PYTHONPATH=ai;backend python -m rag_x7 run --freeze-sha256 <hex> --budget-usd 0.10      # API calls (cached)
  PYTHONPATH=ai;backend python -m rag_x7 evaluate --freeze-sha256 <hex>           # Gold dev labels used here only

Policy note: query-time LLM relevance grading is outside ADR-004's listed LLM uses; this is an offline experiment
explicitly approved without an ADR change. Results are never written to the DB/index, never shown as eligibility,
and never passed to the Rule Engine / Release Gate.

Frozen rules (x7-rules-v1):
- Candidates: X4-a (BM25 top-100 + dense top-100 chunks, document RRF k=60), the FULL union per query.
- Queries: random.Random(0).sample(sorted dev query ids, 3) — selected after this freeze.
- Input: system prompt + one document's full PDF text (pdf_parser pages, fixed boilerplate lines removed by the
  existing chunker rule, page markers) + the query. No Gold, no X6 profile.
- Validation: document_id equal; grade in 0..3 (schema); each quote must appear on the cited page after removing
  all whitespace (declared in advance because PDF line breaks split words; strict collapsed-whitespace match is
  reported too). Grade >= 2 needs >= 1 valid quote.
- Failure: API error / schema failure / id mismatch / grade>=2 without a valid quote -> 1 retry; still failing ->
  status ERROR and the document keeps its ORIGINAL RRF position (never treated as a low grade).
  HTTP 429 uses exponential backoff (1,2,4,8,16 s) and is not counted as the retry.
- Ranking: valid documents sorted by (-grade, RRF rank); ERROR documents re-inserted at their RRF positions.
- Model gpt-4o-mini-2024-07-18, temperature 0, max_completion_tokens 400, concurrency <= 5, response cache by
  hash(model, prompt, schema, query, doc_key, doc sha, input text), runtime budget guard.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import re
import statistics
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "ai"), str(ROOT / "backend")]

from rag_x7.prompt import PROMPT_VERSION, SYSTEM_PROMPT, PointwiseJudgement, build_user_message  # noqa: E402

RULES_VERSION = "x7-rules-v1"
MODEL = "gpt-4o-mini-2024-07-18"
MAX_COMPLETION_TOKENS, CONCURRENCY, SEED, N_QUERIES = 400, 5, 0, 3
PRICE_PER_M = {"input": 0.15, "cached_input": 0.075, "output": 0.60}  # list price; must be re-checked
OUT = ROOT / "storage" / "rag" / "x7"
CACHE = OUT / "cache"
KS = (5, 10)


def sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def schema_json() -> dict:
    return PointwiseJudgement.model_json_schema()


def frozen_core() -> dict:
    return {"rules_version": RULES_VERSION, "prompt_version": PROMPT_VERSION, "model": MODEL,
            "system_prompt_sha256": sha(SYSTEM_PROMPT),
            "schema_sha256": sha(json.dumps(schema_json(), sort_keys=True, ensure_ascii=False)),
            "user_template_sha256": sha(build_user_message("<doc>", [(1, "<page>")], "<query>")),
            "temperature": 0, "max_completion_tokens": MAX_COMPLETION_TOKENS, "concurrency": CONCURRENCY,
            "seed": SEED, "n_queries": N_QUERIES, "candidates": "X4-a full union (BM25/dense top-100 chunks, RRF k=60)",
            "quote_match": "all whitespace removed (official) + collapsed whitespace (reported)",
            "tie_break": "RRF rank", "error_policy": "1 retry, then ERROR keeps RRF position",
            "gold_in_prompt": False, "x6_profile_in_prompt": False}


def check_freeze(expected: str) -> dict:
    path = OUT / "freeze.json"
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError("freeze.json hash mismatch")
    frozen = json.loads(path.read_text(encoding="utf-8"))
    if frozen != frozen_core():
        raise ValueError("prompt / schema / rules changed after freeze")
    return frozen


def cmd_freeze(args):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "freeze.json"
    path.write_text(json.dumps(frozen_core(), ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    d = hashlib.sha256(path.read_bytes()).hexdigest()
    Path(str(path) + ".sha256").write_text(f"{d}  freeze.json\n", encoding="utf-8")
    print(d)


def select_queries(all_ids) -> list[str]:
    return sorted(random.Random(SEED).sample(sorted(all_ids), N_QUERIES))


def cmd_prepare(args):
    check_freeze(args.freeze_sha256)
    from rag_step1.__main__ import load_environment
    from rag_step1.embedding import BgeM3, PINNED_REVISION
    from rag_step1.gold import load_dev_gold
    from rag_step2.corpus import load_corpus
    from rag_step2.retriever import Retriever
    from rag_step2.scope import scope_from_gold
    from rag_x4.__main__ import chunk_doc_list, fuse
    from rag_x6.__main__ import load_document
    load_environment(ROOT / ".env.rag-local")
    gold = load_dev_gold(next((ROOT / "backend" / "dummy_data").glob("*.xlsx")))  # query text + scope only here
    by_id = {q.query_id: q for q in gold.queries}
    chosen = select_queries(by_id)
    emb = BgeM3(PINNED_REVISION, "cpu", cache_folder=str(ROOT / "storage" / "hf_cache"))
    corpus = load_corpus(os.environ["RAG_STRUCTURE_DATABASE_URL"], "structure", emb.spec.model_tag)
    qv = {by_id[i].query: emb.encode([by_id[i].query])[0] for i in chosen}
    retr = Retriever(corpus, lambda s: qv[s])
    doc_cache, queries = {}, {}
    for qid in chosen:
        q = by_id[qid]
        scope, _ = scope_from_gold(q.metadata_filters)
        lists = {m: chunk_doc_list(retr, q.query, m, scope, 100) for m in ("bm25", "dense")}
        fused = fuse(lists, ["bm25", "dense"])
        calls = []
        for rank, doc_key in enumerate(fused, 1):
            if doc_key not in doc_cache:
                identity, pages, raw, parser_version = load_document(doc_key)
                full = "".join(raw[n] for n in sorted(raw))
                doc_cache[doc_key] = {"pages": pages, "sha256": identity.source_sha256, "page_count": len(pages),
                                      "raw_text_sha256": sha(full), "parser_version": parser_version}
            d = doc_cache[doc_key]
            user = build_user_message(doc_key, d["pages"], q.query)
            if user.count("=== PAGE ") != d["page_count"]:
                raise AssertionError(f"{doc_key}: page markers != page count")
            calls.append({"doc_key": doc_key, "rrf_rank": rank, "doc_sha256": d["sha256"], "page_count": d["page_count"],
                          "user_message": user, "user_message_sha256": sha(user)})
        queries[qid] = {"query": q.query, "scope": scope.as_dict(), "candidates": len(fused), "calls": calls}
    data = {"freeze_sha256": args.freeze_sha256, "selected_queries": chosen, "seed": SEED,
            "system_prompt": SYSTEM_PROMPT, "schema": schema_json(), "queries": queries,
            "documents": {k: {x: v[x] for x in ("sha256", "page_count", "raw_text_sha256", "parser_version")}
                          for k, v in doc_cache.items()}}
    path = OUT / "pilot-inputs.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    Path(str(path) + ".sha256").write_text(hashlib.sha256(path.read_bytes()).hexdigest() + "  pilot-inputs.json\n",
                                           encoding="utf-8")
    print(json.dumps({"selected_queries": chosen, "candidates": {k: v["candidates"] for k, v in queries.items()},
                      "calls": sum(len(v["calls"]) for v in queries.values()), "unique_docs": len(doc_cache),
                      "inputs_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}, indent=1))


def nows(s: str) -> str:
    return re.sub(r"\s+", "", s)


def collapse(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def validate(parsed: dict, call: dict, pages: dict[int, str]) -> dict:
    quotes = []
    for qt in parsed["evidence_quotes"]:
        page = pages.get(qt["page_number"])
        quotes.append({"page_number": qt["page_number"], "page_valid": page is not None,
                       "match_nows": page is not None and bool(nows(qt["exact_quote"])) and nows(qt["exact_quote"]) in nows(page),
                       "match_collapsed": page is not None and collapse(qt["exact_quote"]) in collapse(page)})
    problems = []
    if parsed["document_id"] != call["doc_key"]:
        problems.append("document_id mismatch")
    if parsed["relevance_grade"] >= 2 and not any(q["match_nows"] for q in quotes):
        problems.append("grade>=2 without a valid quote")
    return {"quotes": quotes, "problems": problems, "ok": not problems}


def cmd_run(args):
    frozen = check_freeze(args.freeze_sha256)
    from rag_x6.__main__ import ROOT_ENV, load_env_without_override, redact
    load_env_without_override(ROOT_ENV)
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise SystemExit("OPENAI_API_KEY is not set; no API call made")
    data = json.loads((OUT / "pilot-inputs.json").read_text(encoding="utf-8"))
    if data["freeze_sha256"] != args.freeze_sha256 or data["system_prompt"] != SYSTEM_PROMPT:
        raise ValueError("inputs were prepared under another freeze")
    from openai import OpenAI, RateLimitError
    client = OpenAI(api_key=key)
    CACHE.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()
    spent = {"usd": 0.0, "reserved": 0.0}
    reserve = lambda c: (len(c["user_message"]) + len(SYSTEM_PROMPT) + 1500) / 1e6 * PRICE_PER_M["input"] + \
        MAX_COMPLETION_TOKENS / 1e6 * PRICE_PER_M["output"]  # noqa: E731  (chars >= tokens for this corpus)

    def page_map(call):
        return {int(m.group(1)): m.group(2) for m in
                re.finditer(r"=== PAGE (\d+) ===\n(.*?)(?=\n\n=== PAGE \d+ ===\n|\n\n\[질문\])", call["user_message"], re.S)}

    def one(qid, call):
        ckey = sha("|".join([MODEL, frozen["system_prompt_sha256"], frozen["schema_sha256"], data["queries"][qid]["query"],
                             call["doc_key"], call["doc_sha256"], call["user_message_sha256"]]))
        cpath = CACHE / f"{ckey}.json"
        if cpath.exists():
            return qid, call, json.loads(cpath.read_text(encoding="utf-8")) | {"from_cache": True}
        pages = page_map(call)
        if len(pages) != call["page_count"]:
            return qid, call, {"status": "ERROR", "error": "page map mismatch", "attempts": 0}
        attempts, last_err, entry = 0, None, None
        started = time.perf_counter()
        while attempts < 2:
            with lock:
                if spent["usd"] + spent["reserved"] + reserve(call) > args.budget_usd:
                    return qid, call, {"status": "NOT_RUN_BUDGET", "attempts": attempts}
                spent["reserved"] += reserve(call)
            attempts += 1
            res = None
            try:
                for backoff in (1, 2, 4, 8, 16, None):
                    try:
                        res = client.beta.chat.completions.parse(
                            model=MODEL, temperature=0, max_completion_tokens=MAX_COMPLETION_TOKENS,
                            response_format=PointwiseJudgement,
                            messages=[{"role": "system", "content": SYSTEM_PROMPT},
                                      {"role": "user", "content": call["user_message"]}])
                        break
                    except RateLimitError:
                        if backoff is None:
                            raise
                        time.sleep(backoff)
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {redact(str(exc))}"
            finally:
                with lock:
                    spent["reserved"] -= reserve(call)
            if res is None:
                continue
            u = res.usage
            cached = getattr(getattr(u, "prompt_tokens_details", None), "cached_tokens", 0) or 0
            usd = (u.prompt_tokens - cached) / 1e6 * PRICE_PER_M["input"] + cached / 1e6 * PRICE_PER_M["cached_input"] + \
                u.completion_tokens / 1e6 * PRICE_PER_M["output"]
            with lock:
                spent["usd"] += usd
            msg = res.choices[0].message
            parsed = msg.parsed.model_dump() if msg.parsed is not None else None
            v = validate(parsed, call, pages) if parsed else {"ok": False, "problems": ["schema/parse failure"], "quotes": []}
            entry = {"status": "OK" if v["ok"] else "INVALID", "attempts": attempts, "parsed": parsed, "validation": v,
                     "usage": {"input": u.prompt_tokens, "cached_input": cached, "output": u.completion_tokens},
                     "usd": round(usd, 7), "model": res.model, "finish_reason": res.choices[0].finish_reason,
                     "seconds": round(time.perf_counter() - started, 3)}
            if v["ok"]:
                break
            last_err = "; ".join(v["problems"])
        if entry is None or entry["status"] != "OK":
            entry = (entry or {}) | {"status": "ERROR", "error": last_err, "attempts": attempts,
                                     "seconds": round(time.perf_counter() - started, 3)}
        cpath.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
        return qid, call, entry

    jobs = [(qid, c) for qid, q in data["queries"].items() for c in q["calls"]]
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
        results = list(pool.map(lambda j: one(*j), jobs))
    wall = round(time.perf_counter() - started, 2)
    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "freeze_sha256": args.freeze_sha256,
           "budget_usd": args.budget_usd, "spent_usd_this_run": round(spent["usd"], 6), "wall_seconds": wall,
           "results": [{"query_id": qid, "doc_key": c["doc_key"], "rrf_rank": c["rrf_rank"],
                        **{k: v for k, v in e.items() if k != "parsed"}, "parsed": e.get("parsed")} for qid, c, e in results]}
    (OUT / "pilot-run.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    st = [r["status"] for r in out["results"]]
    print(json.dumps({"calls_total": len(st), "status": {s: st.count(s) for s in set(st)},
                      "from_cache": sum(bool(r.get("from_cache")) for r in out["results"]),
                      "spent_usd_this_run": out["spent_usd_this_run"], "wall_seconds": wall}, indent=1))


def rerank(rows) -> list[str]:
    rows = sorted(rows, key=lambda r: r["rrf_rank"])
    n = len(rows)
    errors = {r["rrf_rank"] - 1: r["doc_key"] for r in rows if r["status"] != "OK"}
    valid = sorted((r for r in rows if r["status"] == "OK"), key=lambda r: (-r["parsed"]["relevance_grade"], r["rrf_rank"]))
    out, it = [], iter(valid)
    for i in range(n):
        out.append(errors[i] if i in errors else next(it)["doc_key"])
    return out


def cmd_evaluate(args):
    check_freeze(args.freeze_sha256)
    from rag_step1.gold import load_dev_gold
    from rag_step1.metrics import score_query
    from rag_fusion.__main__ import dev_extra_labels
    xlsx = next((ROOT / "backend" / "dummy_data").glob("*.xlsx"))
    gold = {q.query_id: q for q in load_dev_gold(xlsx).queries}
    hard = dev_extra_labels(xlsx)
    run = json.loads((OUT / "pilot-run.json").read_text(encoding="utf-8"))
    by_q = {}
    for r in run["results"]:
        by_q.setdefault(r["query_id"], []).append(r)
    report = {"queries": {}, "note": "3-query pilot: feasibility/error diagnosis only, not representative"}
    for qid, rows in by_q.items():
        base = [r["doc_key"] for r in sorted(rows, key=lambda r: r["rrf_rank"])]
        llm = rerank(rows)
        rel, hn = set(gold[qid].relevant_documents), set(hard.get(qid, []))
        grade = {r["doc_key"]: (r["parsed"]["relevance_grade"] if r["status"] == "OK" else None) for r in rows}
        m = {}
        for name, ranking in (("x4a", base), ("llm", llm)):
            for k in KS:
                s = score_query(rel, ranking[:k], k)
                m[f"{name}_recall@{k}"], m[f"{name}_mrr@{k}"], m[f"{name}_ndcg@{k}"] = s.recall, s.mrr, s.ndcg
            m[f"{name}_hn@10"] = len(set(ranking[:10]) & hn)
        grades = [g for g in grade.values() if g is not None]
        report["queries"][qid] = {
            "query": gold[qid].query, "candidates": len(rows), "metrics": m,
            "grade_distribution": {g: grades.count(g) for g in (0, 1, 2, 3)},
            "relevant": [{"doc": d, "x4a_rank": base.index(d) + 1 if d in base else None,
                          "llm_rank": llm.index(d) + 1 if d in llm else None, "grade": grade.get(d)} for d in sorted(rel)],
            "hard_negatives": [{"doc": d, "x4a_rank": base.index(d) + 1 if d in base else None,
                                "llm_rank": llm.index(d) + 1 if d in llm else None, "grade": grade.get(d)} for d in sorted(hn)],
            "llm_top10": [(d, grade.get(d), "REL" if d in rel else ("HN" if d in hn else "")) for d in llm[:10]],
            "x4a_top10": [(d, grade.get(d), "REL" if d in rel else ("HN" if d in hn else "")) for d in base[:10]],
            "errors": [r["doc_key"] for r in rows if r["status"] != "OK"]}
    ok = [r for r in run["results"] if r["status"] == "OK"]
    qs = [q for r in ok for q in r["validation"]["quotes"]]
    report["validation"] = {
        "calls": len(run["results"]), "status": {s: sum(r["status"] == s for r in run["results"]) for s in
                                                 ("OK", "INVALID", "ERROR", "NOT_RUN_BUDGET")},
        "retried": sum(r.get("attempts", 0) > 1 for r in run["results"]),
        "quotes": len(qs), "quote_page_valid": sum(q["page_valid"] for q in qs),
        "quote_match_nows": sum(q["match_nows"] for q in qs), "quote_match_collapsed": sum(q["match_collapsed"] for q in qs),
        "grade>=2_without_quote": sum(r["parsed"]["relevance_grade"] >= 2 and not r["validation"]["quotes"] for r in ok)}
    tok_in = sum(r["usage"]["input"] for r in ok if "usage" in r)
    report["cost"] = {"input_tokens": tok_in, "cached_input_tokens": sum(r["usage"]["cached_input"] for r in ok if "usage" in r),
                      "output_tokens": sum(r["usage"]["output"] for r in ok if "usage" in r),
                      "usd": round(sum(r.get("usd", 0) for r in run["results"]), 6),
                      "per_call_seconds": {"p50": statistics.median(r["seconds"] for r in ok),
                                           "max": max(r["seconds"] for r in ok)} if ok else None,
                      "wall_seconds": run["wall_seconds"]}
    (OUT / "pilot-eval.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"validation": report["validation"], "cost": report["cost"],
                      "metrics": {q: v["metrics"] for q, v in report["queries"].items()}}, ensure_ascii=False, indent=1))


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("freeze")
    for name in ("prepare", "run", "evaluate"):
        s = sub.add_parser(name)
        s.add_argument("--freeze-sha256", required=True)
        if name == "run":
            s.add_argument("--budget-usd", type=float, required=True)
    args = p.parse_args(argv)
    {"freeze": cmd_freeze, "prepare": cmd_prepare, "run": cmd_run, "evaluate": cmd_evaluate}[args.cmd](args)


if __name__ == "__main__":
    main()
