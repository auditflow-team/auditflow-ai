"""Run from repo root: PYTHONPATH=ai;backend python -m rag_e3 --help.

E3 chunking experiment on Gold dev only. Experiment DBs are read read-only; Fixed-475 and the
Structure-800 control vectors are computed in memory and cached under a local path.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))


def build_parser() -> argparse.ArgumentParser:
    from rag_step1.embedding import PINNED_REVISION
    p = argparse.ArgumentParser(description="Offline E3 Fixed-size vs Structure-aware chunking on Gold dev")
    p.add_argument("--env-file", type=Path)
    p.add_argument("--gold", type=Path, required=True)
    p.add_argument("--pdf-dir", type=Path, default=Path("backend/dummy_data"))
    p.add_argument("--out", type=Path, default=Path("storage/rag/e3"))
    p.add_argument("--vector-cache", type=Path, default=Path("storage/rag/e3/cache"))
    p.add_argument("--revision", default=PINNED_REVISION)
    p.add_argument("--device", choices=("cpu", "cuda"))
    p.add_argument("--cache", default="hf_cache")
    return p


def _digest(lines) -> str:
    return hashlib.sha256("\n".join(sorted(lines)).encode()).hexdigest()


def main(argv=None):
    args = build_parser().parse_args(argv)
    from chunker import fixed_size_chunks, structure_chunks
    from rag_step1.__main__ import load_environment
    from rag_step1.embedding import BgeM3
    from rag_step1.gold import load_dev_gold
    from rag_step1.pipeline import Profile, write_report
    from rag_step2.corpus import load_corpus
    from rag_step2.experiments import _latency
    from rag_step2.retriever import Retriever
    from rag_e3.boundaries import boundary_metrics, document_marks
    from rag_e3.experiment import (FIXED_CURRENT_SIZE, FIXED_MATCHED_SIZE, STRUCTURE_MAX_CHARS, changes, run_arm,
                                   size_stats, top5_agreement)
    from rag_e3.memory_corpus import compare_corpora, chunk_all, embed_cached, load_sources, parse_sources, to_corpus

    load_environment(args.env_file)
    gold = load_dev_gold(args.gold)  # dev only; holdout rows counted, never parsed
    with Profile() as model_profile:
        embedder = BgeM3(args.revision, args.device, cache_folder=args.cache)
    query_vectors, encode_ms = {}, []
    for q in gold.queries:
        started = time.perf_counter()
        query_vectors[q.query] = embedder.encode([q.query])[0]
        encode_ms.append((time.perf_counter() - started) * 1000)

    def encode(query):
        if query not in query_vectors:
            raise KeyError("Only precomputed dev query embeddings are allowed in offline runs")
        return query_vectors[query]

    tag = embedder.spec.model_tag
    s_url, f_url = os.environ["RAG_STRUCTURE_DATABASE_URL"], os.environ["RAG_FIXED_DATABASE_URL"]
    db_structure, db_fixed = load_corpus(s_url, "structure", tag), load_corpus(f_url, "fixed", tag)
    sources = load_sources(s_url, "structure", args.pdf_dir)
    fixed_sources = load_sources(f_url, "fixed", args.pdf_dir)
    doc_lines = lambda ss: [f"{s.document.doc_key} {s.document.ref.sha256}" for s in ss]
    pdf_lines = [f"{s.path.name.split('_', 1)[0]} {hashlib.sha256(s.path.read_bytes()).hexdigest()}" for s in sources]

    costs = {}
    started = time.perf_counter()
    pages = parse_sources(sources)
    costs["parse_seconds_109_pdfs"] = round(time.perf_counter() - started, 3)
    marks = [document_marks(p) for p in pages]
    chunkings = {}
    for name, fn, kw in (("structure-800", structure_chunks, {"max_chars": STRUCTURE_MAX_CHARS}),
                         ("fixed-500", fixed_size_chunks, {"size": FIXED_CURRENT_SIZE}),
                         ("fixed-475", fixed_size_chunks, {"size": FIXED_MATCHED_SIZE})):
        started = time.perf_counter()
        chunkings[name] = chunk_all(pages, fn, **kw)
        costs[f"chunk_seconds_{name}"] = round(time.perf_counter() - started, 4)
    versions = {name: chunks[0][0].chunker_version for name, chunks in chunkings.items()}

    def texts(name):
        return [c.index_text for doc in chunkings[name] for c in doc]

    vec_s, meta_s = embed_cached(embedder, texts("structure-800"), args.vector_cache, "structure-800")
    vec_f, meta_f = embed_cached(embedder, texts("fixed-475"), args.vector_cache, "fixed-475")
    costs["embedding"] = {"structure-800 (control)": meta_s, "fixed-475": meta_f,
                          "fixed-500": "none (stored DB vectors reused)"}
    mem_structure = to_corpus("memory-structure-800", versions["structure-800"], tag, sources, chunkings["structure-800"], vec_s)
    mem_fixed475 = to_corpus("memory-fixed-475", versions["fixed-475"], tag, sources, chunkings["fixed-475"], vec_f)

    tokenizer = embedder.model.tokenizer
    token_counts = {name: [len(x) for x in tokenizer(texts(name), add_special_tokens=True)["input_ids"]]
                    for name in chunkings}

    retrievers = {"db-structure-800": Retriever(db_structure, encode), "db-fixed-500": Retriever(db_fixed, encode),
                  "memory-structure-800": Retriever(mem_structure, encode),
                  "memory-fixed-475": Retriever(mem_fixed475, encode)}
    arms = {name: run_arm(r, gold.queries) for name, r in retrievers.items()}
    summary = lambda c: {"metrics": {k: c["metrics"][k] for k in ("Recall@5", "MRR@5", "nDCG@5", "answerable_queries")},
                         "retrieval_latency": c["retrieval_latency"]}

    fixed500_check = compare_corpora(
        to_corpus("memory-fixed-500", versions["fixed-500"], tag, fixed_sources, chunkings["fixed-500"], db_fixed.vectors),
        db_fixed)
    for k in ("cosine_min", "cosine_mean", "max_abs_component_diff", "rows_below_0.9999"):
        fixed500_check.pop(k, None)  # vectors were borrowed from the DB; only chunk text equality is meaningful

    report = {
        "experiment": "E3", "split": "dev", "holdout_used": False, "e2e_scenarios_used": False, "offline_no_acl": True,
        "acl_note": "Search ACL allowed-scope format is TBD (contracts §5-A/§9); no ACL applied. Not an ACL verification.",
        "fixed_conditions": {"mode": "hybrid_doc", "depth": 50, "rrf_k": 60, "top_k": 5, "scope": "on",
                             "embedding_model": tag, "fixed_matched_size_rule": "mean BGE-M3 tokens of index_text "
                             "matched to Structure-800 using the pre-run design probe; not tuned on dev"},
        "hashes": {"gold_xlsx_sha256": hashlib.sha256(args.gold.read_bytes()).hexdigest(),
                   "pdf_files_set_sha256": _digest(pdf_lines),
                   "structure_db_documents_set_sha256": _digest(doc_lines(sources)),
                   "fixed_db_documents_set_sha256": _digest(doc_lines(fixed_sources)),
                   "all_equal": _digest(pdf_lines) == _digest(doc_lines(sources)) == _digest(doc_lines(fixed_sources))},
        "chunker_versions": versions,
        "control": {
            "structure_800_memory_vs_db": compare_corpora(mem_structure, db_structure)
                                          | {"retrieval": top5_agreement(arms["db-structure-800"], arms["memory-structure-800"])},
            "fixed_500_memory_chunks_vs_db": fixed500_check,
        },
        "e3a_operating": {"description": "Structure-800 vs Fixed-500, stored DB vectors (current settings)",
                          "structure-800": summary(arms["db-structure-800"]), "fixed-500": summary(arms["db-fixed-500"]),
                          "changes_fixed_vs_structure": changes(arms["db-structure-800"], arms["db-fixed-500"])},
        "e3b_size_matched": {"description": "Structure-800 vs Fixed-475, both embedded by the same in-memory pipeline",
                             "structure-800": summary(arms["memory-structure-800"]),
                             "fixed-475": summary(arms["memory-fixed-475"]),
                             "changes_fixed_vs_structure": changes(arms["memory-structure-800"], arms["memory-fixed-475"]),
                             "reference_db_structure_vs_memory_fixed_475": changes(arms["db-structure-800"],
                                                                                   arms["memory-fixed-475"])},
        "boundaries": {name: boundary_metrics(marks, chunkings[name]) for name in chunkings},
        "sizes": {name: size_stats(chunkings[name], token_counts[name]) for name in chunkings},
        "per_query": {name: arms[name]["queries"] for name in arms},
        "costs": costs,
        "run": {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "git_head": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
                "model_load_profile": model_profile.result(), "query_encoding_latency": _latency(encode_ms),
                "device": embedder.spec.device},
    }
    write_report(args.out / "e3-chunking.json", report)
    print(json.dumps({k: report[k] for k in ("hashes", "control", "boundaries")}
                     | {"e3a": {k: report["e3a_operating"][k] for k in ("structure-800", "fixed-500")},
                        "e3b": {k: report["e3b_size_matched"][k] for k in ("structure-800", "fixed-475")},
                        "sizes": {k: v["bge_m3_tokens_index_text"] for k, v in report["sizes"].items()},
                        "costs": costs}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
