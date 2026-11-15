"""Document Focus Simple 실행기 (실험 전용). 결과(요약·근거 포함)는 ``/storage`` 아래, 커밋하지 않음. 사용법: README.md

    python -m rag_focus_eval.simple.cli_simple freeze-prompts --input <in.json> --out <frozen.jsonl>   # 호출 없음
    python -m rag_focus_eval.simple.cli_simple run --backend openai|ollama --input <in.json> --frozen-prompts <jsonl> --out <run.json> ...
    python -m rag_focus_eval.simple.cli_simple proxy-from-v4 <gpt_v4_full.json> <out.json>   # v4 원출력을 새 검증기로 (호출 없음, 참고용)
    python -m rag_focus_eval.simple.cli_simple rescore|judge-sheet|judge-metrics|compare|contract ...
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

from rag_focus_eval.simple import evaluate_simple as E
from rag_focus_eval.simple import focus_simple as F
from rag_focus_eval.v4 import backends_v4 as B

HERE = Path(__file__).parent
DEFAULT_LABELS = HERE.parent / "v4" / "data" / "role_labels_claude_v1.json"
DEFAULT_GOLD_PAGES = HERE.parent / "data" / "focus_eval_gold_pages_v1.json"
TRANSFER_ENV = "EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER"
CODE_FILES = ("focus_simple.py", "evaluate_simple.py", "cli_simple.py", "snapshot.py", "JUDGE_RUBRIC.md")
DEPS = ("rag_focus_eval/v4/focus_v4.py", "rag_focus_eval/v4/backends_v4.py", "rag_focus_eval/validator_v3s.py",
        "rag_focus_eval/validator_v3x.py", "rag_service/document_focus.py", "rag_service/focus_checks.py",
        "rag_service/local_backend.py", "rag_service/openai_backend.py", "rag_service/answer.py")


def _runtime(snapshot=None):
    """DB(읽기 전용)+PDF, 또는 ``--snapshot``이면 코퍼스 스냅샷 파일 (DB·PDF 파서 불필요, 강의실 PC용)."""
    if snapshot:
        from rag_focus_eval.simple.snapshot import load_snapshot
        return load_snapshot(snapshot)
    from sqlalchemy import create_engine
    from app.search.runtime import document_locator  # noqa: E402
    from app.governance.file_access import FILES_DIR_ENV
    from rag_service.compat import CorpusConfig
    from rag_service.corpus import load_operational_corpus
    from rag_service.pages import StoredPdfPageSource
    url, files = os.environ.get("DATABASE_URL", "").strip(), os.environ.get(FILES_DIR_ENV, "").strip()
    if not url or not files:
        raise SystemExit("DATABASE_URL and DOCUMENT_STORAGE_PATH are required")
    cfg = CorpusConfig.from_env()
    eng = create_engine(url, connect_args={"options": "-c default_transaction_read_only=on"})
    corpus, info = load_operational_corpus(eng, cfg.model_tag, cfg.chunker_version)
    return corpus.chunks, StoredPdfPageSource(files, document_locator(eng)), cfg, info


def code_hashes():
    out = {n: E.file_sha256(HERE / n) for n in CODE_FILES if (HERE / n).exists()}
    for d in DEPS:
        p = HERE.parent.parent / d
        if p.exists():
            out[d] = E.file_sha256(p)
    return out


def _refuse(path):
    if Path(path).exists():
        print(f"refuse to overwrite {path}", file=sys.stderr)
        return True
    return False


def _items(path, only=None):
    items = json.loads(Path(path).read_text(encoding="utf-8"))["items"]
    if not only:
        return items
    want = [w.strip() for w in only.split(",") if w.strip()]
    picked = [i for i in items if f"{i['candidate_id']}#{i['item_no']}" in want]
    if len(picked) != len(set(want)):
        raise SystemExit("unknown items in --only")
    return picked


def load_frozen(path):
    recs = [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
    return {(r["item"], r["doc_key"]): r for r in recs}


def cmd_freeze(a):
    if _refuse(a.out):
        return 2
    chunks, _pages, cfg, info = _runtime(a.snapshot)
    docs = E.documents_by_key(chunks)
    recs = []
    for it in _items(a.input):
        iid = f"{it['candidate_id']}#{it['item_no']}"
        for rank, key in enumerate(it["top5"], 1):
            ref, title = docs[key]
            secs = F.build_sections(chunks, ref)
            lines = F.build_lines(secs)
            user = F.user_message(it["request_text"], title, lines)
            recs.append({"item": iid, "rank": rank, "doc_key": key, "document_id": str(ref.document_id), "version": ref.version,
                         "doc_sha256": ref.sha256, "n_sections": len(secs), "n_lines": len(lines),
                         "page_range": [min(s.page_start for s in secs), max(s.page_end for s in secs)],
                         "prompt_chars": len(F.SYSTEM_PROMPT) + len(user),
                         "prompt_sha256": F.prompt_sha256(F.SYSTEM_PROMPT, user, F.schema())})
    Path(a.out).write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in recs) + "\n", encoding="utf-8")
    ch = [r["prompt_chars"] for r in recs]
    print(json.dumps({"documents": len(recs), "prompt_chars_total": sum(ch), "prompt_chars_max": max(ch),
                      "contract": F.contract_fingerprint(), "corpus_fingerprint": info.fingerprint,
                      "file_sha256": E.file_sha256(a.out)}, indent=1))
    return 0


def cmd_run(a):
    if _refuse(a.out):
        return 2
    frozen = load_frozen(a.frozen_prompts)
    items = _items(a.input, a.only)
    want = {(f"{i['candidate_id']}#{i['item_no']}", k) for i in items for k in i["top5"]}
    if not want <= set(frozen):
        print("STOP: documents missing from the frozen prompt file. No model was called.", file=sys.stderr)
        return 3
    env = dict(os.environ)
    if a.backend == "openai":
        be = B.make_openai_backend(env)
        if be is None:
            raise SystemExit("OPENAI_API_KEY is not set")
        svc = F.Service(be, external_transfer_approved=(env.get(TRANSFER_ENV) or "").strip() == "approved",
                        max_parallel=a.max_parallel or 5, expected_prompts={k: v["prompt_sha256"] for k, v in frozen.items()})
    else:
        from rag_service.answer import LOCAL_URL_ENV
        url = (env.get(LOCAL_URL_ENV) or "").strip()
        if not url:
            raise SystemExit(f"{LOCAL_URL_ENV} is not set")
        svc = F.Service(B.ExperimentOllamaBackend(url), max_parallel=a.max_parallel or 1,
                        expected_prompts={k: v["prompt_sha256"] for k, v in frozen.items()})
    if not svc.transfer_allowed():
        print("BLOCKED: external document transfer is not approved (contracts §0-3). No model was called.", file=sys.stderr)
        return 2
    budget = None
    if a.backend == "openai":
        if a.price_in is None or a.price_out is None or a.budget_usd is None:
            print("openai needs --price-in, --price-out, --budget-usd", file=sys.stderr)
            return 2
        chars = sum(frozen[k]["prompt_chars"] for k in want)
        est = round(chars / a.chars_per_token * a.price_in / 1e6 + len(want) * B.GENERATION["max_output_tokens"] * a.price_out / 1e6, 4)
        print(f"estimate: calls={len(want)} prompt_chars={chars} upper_bound_usd={est}", file=sys.stderr)
        if est > a.budget_usd:
            print(f"STOP: estimate {est} > budget {a.budget_usd}. No model was called.", file=sys.stderr)
            return 3
        budget = lambda rows: (E.usage_metrics(rows, [0], price_in=a.price_in, price_out=a.price_out)["cost_usd"] or 0) < a.budget_usd
    chunks, pages, cfg, info = _runtime(a.snapshot)
    gp = json.loads(Path(a.gold_pages).read_text(encoding="utf-8"))["pages"]
    out = E.run_eval(items, svc, chunks, pages, budget=budget, gold_pages=gp, on_item=lambda n: print(f"item {n}", file=sys.stderr))
    labels = E.load_relevance_labels(a.labels)
    be = svc.backend
    m = E.all_metrics(out["rows"], out["top5_wall_ms"], labels, price_in=a.price_in, price_out=a.price_out,
                      num_ctx=getattr(be, "num_ctx", None), max_output=getattr(be, "max_output_tokens", None))
    g = B.GENERATION
    meta = {"label": a.label or f"{a.backend}:{svc.model}", "backend": a.backend, "model": svc.model,
            "prompt_version": F.PROMPT_VERSION, "validator_version": F.VALIDATOR_VERSION, "contract": F.contract_fingerprint(),
            "input": str(a.input), "input_sha256": E.file_sha256(a.input), "corpus_fingerprint": info.fingerprint,
            "labels_sha256": E.file_sha256(a.labels), "frozen_prompts_sha256": E.file_sha256(a.frozen_prompts),
            "generation": {"temperature": g["temperature"], "max_output_tokens": g["max_output_tokens"], **g[a.backend]},
            "code_sha256": code_hashes(), "only": a.only, "stopped": out["stopped"],
            "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    Path(a.out).write_text(json.dumps({"meta": meta, "metrics": m, **out}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"label": meta["label"], "stopped": out["stopped"], "status": m["status"]["status_counts"],
                      "coverage_HM": m["coverage"]["HM"], "usage": m["usage"]["tokens"], "cost_usd": m["usage"]["cost_usd"]},
                     ensure_ascii=False, indent=1))
    return 0


def cmd_proxy(a):
    """v4 원출력의 요약 문장을 새 검증기로 다시 검증 (호출 없음). v4 프롬프트로 만든 문장이므로 새 프롬프트 성능의 예측이 아님."""
    if _refuse(a.out):
        return 2
    v4 = json.loads(Path(a.v4).read_text(encoding="utf-8"))
    chunks, pages, cfg, info = _runtime()
    docs = E.documents_by_key(chunks)
    rows = []
    for r in v4["rows"]:
        raw4 = r.get("raw") or {}
        sents = [{"text": s.get("text"), "evidence_lines": s.get("evidence_lines")} for s in raw4.get("summary_sentences") or []
                 if isinstance(s, dict)]
        raw = {"has_related_content": bool(sents), "summary_sentences": sents}
        ref = docs[r["doc_key"]][0]
        lines = F.build_lines(F.build_sections(chunks, ref))
        v = F.validate(raw, lines, pages(ref), r["request_text"]) if raw4 else None
        rows.append({**{k: r[k] for k in ("item", "rank", "doc_key", "request_text", "labelled", "gold_corrected", "gold_strict",
                                          "gold_pages")},
                     "status": v.status if v else "UNAVAILABLE", "reason": v.reason if v else r["reason"],
                     "message": v.message if v else None, "partial": v.partial if v else False,
                     "sentences": list(v.sentences) if v else [], "sources": list(v.sources) if v else [],
                     "dropped": list(v.dropped) if v else [], "raw": raw, "evidence_text": None, "called": True,
                     "input_tokens": r["input_tokens"], "output_tokens": r["output_tokens"], "latency_ms": r["latency_ms"],
                     "finish_reason": r["finish_reason"], "v4_status": r["status"], "v4_reason": r["reason"], "v4_role": r["role"]})
    labels = E.load_relevance_labels(DEFAULT_LABELS)
    m = E.all_metrics(rows, v4["top5_wall_ms"], labels)
    Path(a.out).write_text(json.dumps({"note": "v4 원출력 + simple 검증기 (참고용 프록시, 호출 없음)", "source_sha256": E.file_sha256(a.v4),
                                       "contract": F.contract_fingerprint(), "metrics": m, "rows": rows}, ensure_ascii=False, indent=1),
                           encoding="utf-8")
    print(json.dumps({"status": m["status"], "coverage_HM": m["coverage"]["HM"], "sources": m["sources"]}, ensure_ascii=False, indent=1))
    return 0


def cmd_revalidate(a):
    """저장된 실행 결과의 모델 원출력을 **현재 검증기**로 다시 검증 (호출 없음). 원본 파일은 바꾸지 않고 새 파일로 저장."""
    if _refuse(a.out):
        return 2
    run = json.loads(Path(a.run).read_text(encoding="utf-8"))
    chunks, pages, cfg, info = _runtime(a.snapshot)
    docs = E.documents_by_key(chunks)
    rows = []
    for r in run["rows"]:
        raw = r.get("raw")
        if raw is None or not r.get("called") or r["status"] == "UNAVAILABLE" or r.get("finish_reason") != "stop":
            rows.append(dict(r))  # 호출 전 차단·잘림·JSON 실패는 그대로
            continue
        ref = docs[r["doc_key"]][0]
        lines = F.build_lines(F.build_sections(chunks, ref))
        by_no = {ln.line_no: ln for ln in lines}
        v = F.validate(raw, lines, pages(ref), r["request_text"])
        rows.append({**r, "status": v.status, "reason": v.reason, "message": v.message, "partial": v.partial,
                     "sentences": list(v.sentences), "sources": list(v.sources), "dropped": list(v.dropped),
                     "evidence_text": "\n".join(by_no[i].text for i in sorted({i for k in v.sentences for i in k["lines"]})) or None,
                     "status_before": r["status"], "validator_before": run["meta"].get("validator_version")})
    g = run["meta"].get("generation") or {}
    m = E.all_metrics(rows, run["top5_wall_ms"], E.load_relevance_labels(a.labels), price_in=a.price_in, price_out=a.price_out,
                      num_ctx=g.get("num_ctx"), max_output=g.get("max_output_tokens"))
    meta = {**run["meta"], "validator_version": F.VALIDATOR_VERSION, "contract": F.contract_fingerprint(), "code_sha256": code_hashes(),
            "revalidated_from": a.run, "revalidated_from_sha256": E.file_sha256(a.run),
            "contract_before": run["meta"].get("contract"), "revalidated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    Path(a.out).write_text(json.dumps({"meta": meta, "metrics": m, "rows": rows, "top5_wall_ms": run["top5_wall_ms"],
                                       "stopped": run.get("stopped")}, ensure_ascii=False, indent=1), encoding="utf-8")
    changed = [(r["item"], r["doc_key"], r.get("status_before"), r["status"]) for r in rows if r.get("status_before") not in (None, r["status"])]
    print(json.dumps({"changed": changed, "status": m["status"]["status_counts"], "contract": meta["contract"]}, ensure_ascii=False, indent=1))
    return 0


def cmd_export_snapshot(a):
    """(DB가 있는 PC에서) 고정 입력 Top 5 문서의 저장 청크·PDF 페이지 원문을 스냅샷으로. 문서 원문 포함 → Git에 올리지 않음."""
    if _refuse(a.out):
        return 2
    from rag_focus_eval.simple.snapshot import export_snapshot
    chunks, pages, cfg, info = _runtime()
    snap = export_snapshot(_items(a.input), chunks, pages, fingerprint=info.fingerprint, model_tag=cfg.model_tag,
                           chunker_version=cfg.chunker_version)
    Path(a.out).write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"documents": len(snap["documents"]), "chunks": sum(len(d["chunks"]) for d in snap["documents"]),
                      "pages": sum(len(d["pages"]) for d in snap["documents"]), "corpus_fingerprint": info.fingerprint,
                      "file_sha256": E.file_sha256(a.out)}, indent=1))
    return 0


def cmd_rescore(a):
    run = json.loads(Path(a.run).read_text(encoding="utf-8"))
    g = run["meta"].get("generation") or {}
    m = E.all_metrics(run["rows"], run["top5_wall_ms"], E.load_relevance_labels(a.labels), price_in=a.price_in,
                      price_out=a.price_out, num_ctx=g.get("num_ctx"), max_output=g.get("max_output_tokens"))
    print(json.dumps({"run_sha256": E.file_sha256(a.run), "metrics": m}, ensure_ascii=False, indent=1))
    return 0


def cmd_judge_sheet(a):
    if _refuse(a.out):
        return 2
    run = json.loads(Path(a.run).read_text(encoding="utf-8"))
    n = E.write_judge_csv(run["rows"], E.load_relevance_labels(a.labels), a.out, run_label=run.get("meta", {}).get("label", "proxy"))
    print(f"judge sheet: {n} rows -> {a.out}", file=sys.stderr)
    return 0


def cmd_judge_metrics(a):
    with open(a.csv, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    print(json.dumps(E.judge_metrics(rows, related_total=a.related_total), ensure_ascii=False, indent=1))
    return 0


def cmd_compare(a):
    x, y = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (a.a, a.b))
    print(json.dumps(E.compare_runs(x, y), ensure_ascii=False, indent=1))
    return 0


def cmd_contract(_a):
    print(json.dumps({"prompt_version": F.PROMPT_VERSION, "validator_version": F.VALIDATOR_VERSION, "contract": F.contract_fingerprint(),
                      "generation": B.GENERATION, "code_sha256": code_hashes(), "labels_sha256": E.file_sha256(DEFAULT_LABELS)},
                     ensure_ascii=False, indent=1))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="rag_focus_eval.simple")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("freeze-prompts"); f.add_argument("--input", required=True); f.add_argument("--out", required=True)
    f.add_argument("--snapshot")
    es = sub.add_parser("export-snapshot"); es.add_argument("--input", required=True); es.add_argument("--out", required=True)
    r = sub.add_parser("run")
    r.add_argument("--backend", choices=["openai", "ollama"], required=True)
    for k in ("--input", "--frozen-prompts", "--out"):
        r.add_argument(k, required=True)
    r.add_argument("--labels", default=str(DEFAULT_LABELS)); r.add_argument("--gold-pages", default=str(DEFAULT_GOLD_PAGES))
    r.add_argument("--label"); r.add_argument("--only"); r.add_argument("--max-parallel", type=int)
    r.add_argument("--price-in", type=float); r.add_argument("--price-out", type=float); r.add_argument("--budget-usd", type=float)
    r.add_argument("--chars-per-token", type=float, default=1.0)
    r.add_argument("--snapshot", help="코퍼스 스냅샷 JSON (DB·PDF 대신)")
    p = sub.add_parser("proxy-from-v4"); p.add_argument("v4"); p.add_argument("out")
    rv = sub.add_parser("revalidate"); rv.add_argument("run"); rv.add_argument("out")
    rv.add_argument("--labels", default=str(DEFAULT_LABELS)); rv.add_argument("--price-in", type=float); rv.add_argument("--price-out", type=float)
    rv.add_argument("--snapshot")
    s = sub.add_parser("rescore"); s.add_argument("run"); s.add_argument("--labels", default=str(DEFAULT_LABELS))
    s.add_argument("--price-in", type=float); s.add_argument("--price-out", type=float)
    j = sub.add_parser("judge-sheet"); j.add_argument("run"); j.add_argument("out"); j.add_argument("--labels", default=str(DEFAULT_LABELS))
    jm = sub.add_parser("judge-metrics"); jm.add_argument("csv"); jm.add_argument("--related-total", type=int)
    c = sub.add_parser("compare"); c.add_argument("a"); c.add_argument("b")
    sub.add_parser("contract")
    a = ap.parse_args(argv)
    return {"freeze-prompts": cmd_freeze, "run": cmd_run, "proxy-from-v4": cmd_proxy, "revalidate": cmd_revalidate, "export-snapshot": cmd_export_snapshot, "rescore": cmd_rescore,
            "judge-sheet": cmd_judge_sheet, "judge-metrics": cmd_judge_metrics, "compare": cmd_compare, "contract": cmd_contract}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
