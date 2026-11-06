"""Run from repo root: PYTHONPATH=ai;backend python -m rag_step1 --help."""

import argparse
import json
import os
from pathlib import Path
import sys

# Backend remains read-only; existing seed and models are reused.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))


def load_environment(path: Path | None):
    if path:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if line.strip() and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                os.environ[key.strip()] = value.strip()


def build_parser() -> argparse.ArgumentParser:
    from rag_step1.embedding import PINNED_REVISION
    parser = argparse.ArgumentParser(description="Offline RAG STEP 1; holdout evaluation is disabled")
    parser.add_argument("--env-file", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "index", "validate"):
        p = sub.add_parser(name)
        p.add_argument("--experiment", choices=("structure", "fixed"), required=True)
        p.add_argument("--url-env", required=True, help="Environment variable NAME, never a literal secret URL")
        if name in ("prepare", "index"):
            p.add_argument("--pdf-dir", type=Path, default=Path("backend/dummy_data"))
        if name == "prepare":
            p.add_argument("--metadata", type=Path, required=True)
        if name == "index":
            p.add_argument("--revision", default=PINNED_REVISION,
                           help="Hugging Face commit SHA or branch/tag (resolved to a SHA); default is pinned")
            p.add_argument("--device", choices=("cpu", "cuda"))
            p.add_argument("--batch-size", type=int, default=8)
            p.add_argument("--cache", default="hf_cache")
            p.add_argument("--report", type=Path, required=True)
        if name == "validate":
            p.add_argument("--index-report", type=Path, required=True)
    p = sub.add_parser("gold-info")
    p.add_argument("--gold", type=Path, required=True)
    p = sub.add_parser("evaluate-dev")
    p.add_argument("--gold", type=Path, required=True)
    p.add_argument("--predictions", type=Path, required=True)
    p.add_argument("--report", type=Path, required=True)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    load_environment(args.env_file)
    if args.command in ("gold-info", "evaluate-dev"):
        from rag_step1.gold import load_dev_gold
        from rag_step1.metrics import evaluate_dev
        gold = load_dev_gold(args.gold)
        if args.command == "gold-info":
            print(json.dumps({"split_counts": gold.split_counts, "dev_loaded": len(gold.queries),
                              "holdout_loaded": 0, "dev_no_answer": sum(not q.relevant_documents for q in gold.queries)}))
        else:
            from rag_step1.pipeline import write_report
            predictions = json.loads(args.predictions.read_text(encoding="utf-8"))
            if not isinstance(predictions, dict) or any(
                not isinstance(hits, list) or any(not isinstance(h, str) for h in hits)
                for hits in predictions.values()
            ):
                raise ValueError("Predictions must map dev query IDs to ranked document-ID lists")
            report = evaluate_dev(gold.queries, predictions)
            write_report(args.report, report)
            print(json.dumps(report))
        return
    url = os.environ[args.url_env]
    if args.command == "prepare":
        from rag_step1.local_db import prepare
        prepare(url, args.experiment, args.metadata, args.pdf_dir)
        return
    from rag_step1.store import ChunkStore
    store = ChunkStore(url, args.experiment)
    try:
        if args.command == "index":
            from rag_step1.embedding import BgeM3
            from rag_step1.pipeline import Profile, run_index
            with Profile() as model_profile:
                embedder = BgeM3(args.revision, args.device, args.batch_size, cache_folder=args.cache)
            report = run_index(store, embedder, args.pdf_dir, args.report)
            report["model_load_profile"] = model_profile.result()
            from rag_step1.pipeline import write_report
            write_report(args.report, report)
            print(json.dumps({k: v for k, v in report.items() if k != "documents"}))
        else:
            from rag_step1.embedding import validate_vectors
            report = json.loads(args.index_report.read_text(encoding="utf-8"))
            if report["experiment"] != args.experiment or report["status"] != "complete":
                raise ValueError("Expected completed report for this experiment")
            rows = store.current_rows(report["embedding_model"])
            vectors = [json.loads(r["embedding"]) for r in rows]
            validate_vectors(vectors, len(rows))
            documents = {str(r["document_id"]) for r in rows}
            if len(rows) != report["chunks"] or len(documents) != len(report["documents"]):
                raise ValueError("DB/report mismatch or stale document chunks")
            from sqlalchemy import text
            with store.engine.connect() as conn:
                total = conn.execute(text("SELECT count(*) FROM public.document_chunks")).scalar_one()
                versions = conn.execute(text("SELECT DISTINCT chunker_version FROM public.document_chunks")).scalars().all()
            if total != len(rows) or versions != [store.chunker_version]:
                raise ValueError("Database contains stale/model-mismatched/foreign experiment rows")
            print(json.dumps({"experiment": args.experiment, "rows": len(rows),
                              "documents": len(documents), "dimension": 1024, "finite": True}))
    finally:
        store.engine.dispose()


if __name__ == "__main__":
    main()
