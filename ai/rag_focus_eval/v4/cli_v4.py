"""Document Focus v4 실행기 (실험 전용). 사용법·환경 점검: ``README.md``. 결과(요약·인용 포함)는 ``/storage`` 아래, 커밋하지 않음.

    # 0) 입력 동결 (모델 호출 없음): 렌더링된 실제 입력 190건의 SHA-256 + 크기
    python -m rag_focus_eval.v4.cli_v4 freeze-prompts --input <in.json> --out storage/rag/focus/v4_frozen_prompts_<date>.jsonl
    # 1) GPT (승인 스위치 + 단가·상한 필수) / 2) Qwen (로컬, 승인 불필요)
    python -m rag_focus_eval.v4.cli_v4 run --backend openai --frozen-prompts <jsonl> --price-in 0.75 --price-out 4.5 --budget-usd 3 ...
    python -m rag_focus_eval.v4.cli_v4 run --backend ollama --frozen-prompts <jsonl> ...
    # 3) 재채점·기준선·판정표·비교 (호출 없음)
    python -m rag_focus_eval.v4.cli_v4 rescore <run.json> / baseline-v3 <v3.json> / judge-sheet <run.json> <csv> / compare <a> <b>

키·질문·본문·요약은 화면에 출력하지 않습니다 (지표만).
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

from rag_service.answer import Completion
from rag_focus_eval.v4 import backends_v4 as B
from rag_focus_eval.v4 import focus_v4 as F
from rag_focus_eval.v4 import evaluate_v4 as E

HERE = Path(__file__).parent
DEFAULT_LABELS = HERE / "data" / "role_labels_claude_v1.json"
DEFAULT_GOLD_PAGES = HERE.parent / "data" / "focus_eval_gold_pages_v1.json"
EXTERNAL_DOC_TRANSFER_ENV = "EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER"  # v3와 같은 승인 스위치 (평가 프로세스에만)
CODE_FILES = ("focus_v4.py", "backends_v4.py", "evaluate_v4.py", "cli_v4.py", "ROLE_RUBRIC.md", "JUDGE_RUBRIC.md")


class DryRunBackend:
    """[ESTIMATE ONLY] 모델을 부르지 않음. 프롬프트 크기만 셈. 항상 INSUFFICIENT_EVIDENCE (지표 의미 없음)."""
    runs_locally, model, max_output_tokens = True, "dry-run", B.GENERATION["max_output_tokens"]

    def __init__(self):
        self.calls = []

    def complete(self, system, user, schema):
        self.calls.append(len(system) + len(user))
        raw = {"target": {"descriptor": "", "keys": []}, "document_identity": {"lines": [], "keys": []},
               "document_role": F.INSUFFICIENT_EVIDENCE, "mismatch": {"question_value": "", "document_value": "", "line": 0},
               "requirements": [], "summary_sentences": [], "answer_scope": "NOT_FOUND"}
        return Completion(json.dumps(raw), "stop", None, self.model, None, None)


def _runtime():
    from sqlalchemy import create_engine
    from app.search.runtime import document_locator  # noqa: E402
    from app.governance.file_access import FILES_DIR_ENV
    from rag_service.compat import CorpusConfig
    from rag_service.corpus import load_operational_corpus
    from rag_service.pages import StoredPdfPageSource
    url, files_dir = os.environ.get("DATABASE_URL", "").strip(), os.environ.get(FILES_DIR_ENV, "").strip()
    if not url or not files_dir:
        raise SystemExit("DATABASE_URL and DOCUMENT_STORAGE_PATH are required")
    cfg = CorpusConfig.from_env()
    engine = create_engine(url, connect_args={"options": "-c default_transaction_read_only=on"})
    corpus, info = load_operational_corpus(engine, cfg.model_tag, cfg.chunker_version)
    return corpus.chunks, StoredPdfPageSource(files_dir, document_locator(engine)), cfg, info


def code_hashes() -> dict:
    out = {n: E.file_sha256(HERE / n) for n in CODE_FILES if (HERE / n).exists()}
    for dep in ("rag_service/document_focus.py", "rag_service/focus_checks.py", "rag_focus_eval/validator_v3s.py",
                "rag_focus_eval/validator_v3x.py", "rag_service/local_backend.py", "rag_service/openai_backend.py"):
        p = HERE.parent.parent / dep
        if p.exists():
            out[dep] = E.file_sha256(p)
    return out


def _items(path, only=None):
    items = json.loads(Path(path).read_text(encoding="utf-8"))["items"]
    if only:
        want = [w.strip() for w in only.split(",") if w.strip()]
        picked = [i for i in items if f"{i['candidate_id']}#{i['item_no']}" in want]
        missing = set(want) - {f"{i['candidate_id']}#{i['item_no']}" for i in picked}
        if missing:
            raise SystemExit(f"unknown items: {sorted(missing)}")
        return picked
    return items


def load_frozen(path) -> dict:
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line)
            out[(r["item"], r["doc_key"])] = r["prompt_sha256"]
    return out


def cmd_freeze_prompts(args) -> int:
    """렌더링된 실제 입력을 문서마다 SHA-256으로 동결 (본문은 저장하지 않음 — 해시·크기·줄 수만). 모델 호출 없음."""
    if Path(args.out).exists():
        print(f"refuse to overwrite {args.out}", file=sys.stderr)
        return 2
    items = _items(args.input)
    chunks, pages, cfg, info = _runtime()
    docs = E.documents_by_key(chunks)
    recs = []
    for it in items:
        iid = f"{it['candidate_id']}#{it['item_no']}"
        for rank, key in enumerate(it["top5"], 1):
            ref, title = docs[key]
            sections = F.build_sections(chunks, ref)
            lines = F.build_lines(sections)
            user = F.user_message_v4(it["request_text"], title, lines)
            recs.append({"item": iid, "rank": rank, "doc_key": key, "document_id": str(ref.document_id),
                         "version": getattr(ref, "version", None), "doc_sha256": getattr(ref, "sha256", None),
                         "n_sections": len(sections), "n_lines": len(lines),
                         "page_range": [min(s.page_start for s in sections), max(s.page_end for s in sections)] if sections else None,
                         "prompt_chars": len(F.SYSTEM_PROMPT) + len(user),
                         "prompt_sha256": F.prompt_sha256(F.SYSTEM_PROMPT, user, F.focus_schema_v4())})
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in recs) + "\n", encoding="utf-8")
    chars = [r["prompt_chars"] for r in recs]
    print(json.dumps({"documents": len(recs), "prompt_chars_total": sum(chars), "prompt_chars_max": max(chars),
                      "prompt_chars_mean": round(sum(chars) / len(chars), 1), "contract": F.contract_fingerprint(),
                      "corpus_fingerprint": info.fingerprint, "file_sha256": E.file_sha256(args.out)}, indent=1))
    return 0


def _service(args, env, expected):
    if args.backend == "openai":
        be = B.make_openai_backend(env)
        if be is None:
            raise SystemExit("OPENAI_API_KEY is not set")
        approved = (env.get(EXTERNAL_DOC_TRANSFER_ENV) or "").strip() == "approved"
        return F.DocumentFocusServiceV4(be, external_transfer_approved=approved, max_parallel=args.max_parallel or 5,
                                        backend_name="openai", expected_prompts=expected)
    if args.backend == "ollama":
        from rag_service.answer import LOCAL_URL_ENV
        url = (env.get(LOCAL_URL_ENV) or "").strip()
        if not url:
            raise SystemExit(f"{LOCAL_URL_ENV} is not set")
        return F.DocumentFocusServiceV4(B.ExperimentOllamaBackend(url), max_parallel=args.max_parallel or 1,
                                        backend_name="ollama", expected_prompts=expected)
    raise SystemExit("unknown backend")


def _meta(args, svc, info, cfg, frozen_sha, extra=None):
    g = B.GENERATION
    return {"label": args.label or f"{args.backend}:{svc.model}", "backend": args.backend, "model": svc.model,
            "prompt_version": F.PROMPT_VERSION, "validator_version": F.VALIDATOR_VERSION, "contract": F.contract_fingerprint(),
            "input": str(args.input), "input_sha256": E.file_sha256(args.input), "corpus_fingerprint": info.fingerprint,
            "model_tag": cfg.model_tag, "chunker_version": cfg.chunker_version,
            "labels": str(args.labels), "labels_sha256": E.file_sha256(args.labels),
            "frozen_prompts": str(args.frozen_prompts), "frozen_prompts_sha256": frozen_sha,
            "generation": {"temperature": g["temperature"], "max_output_tokens": g["max_output_tokens"], **g[args.backend]},
            "code_sha256": code_hashes(), "max_parallel": svc.max_parallel, "only": args.only,
            "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **(extra or {})}


def cmd_run(args) -> int:
    if Path(args.out).exists():
        print(f"refuse to overwrite {args.out}", file=sys.stderr)
        return 2
    expected = load_frozen(args.frozen_prompts)
    frozen_sha = E.file_sha256(args.frozen_prompts)
    items = _items(args.input, args.only)
    chunks, pages, cfg, info = _runtime()
    env = dict(os.environ)
    svc = _service(args, env, expected)
    if not svc.transfer_allowed():
        print("BLOCKED: external document transfer is not approved (contracts §0-3). No model was called.", file=sys.stderr)
        return 2
    want = {(f"{i['candidate_id']}#{i['item_no']}", k) for i in items for k in i["top5"]}
    if not want <= set(expected):
        print("STOP: some documents are not in the frozen prompt file. No model was called.", file=sys.stderr)
        return 3
    budget, price_in, price_out = None, args.price_in, args.price_out
    if args.backend == "openai":
        if price_in is None or price_out is None or args.budget_usd is None:
            print("openai needs --price-in, --price-out and --budget-usd", file=sys.stderr)
            return 2
        frozen_chars = {(json.loads(l)["item"], json.loads(l)["doc_key"]): json.loads(l)["prompt_chars"]
                        for l in Path(args.frozen_prompts).read_text(encoding="utf-8").splitlines() if l.strip()}
        chars = sum(frozen_chars[k] for k in want)
        est = round(chars / args.chars_per_token * price_in / 1e6 + len(want) * B.GENERATION["max_output_tokens"] * price_out / 1e6, 4)
        print(f"estimate: calls={len(want)} prompt_chars={chars} upper_bound_usd={est}", file=sys.stderr)
        if est > args.budget_usd:
            print(f"STOP: estimate {est} > budget {args.budget_usd}. No model was called.", file=sys.stderr)
            return 3

        def budget(rows):
            u = E.usage_metrics(rows, [0], price_in=price_in, price_out=price_out)
            return (u["cost_usd"] or 0) < args.budget_usd
    gold_pages = json.loads(Path(args.gold_pages).read_text(encoding="utf-8"))["pages"] if args.gold_pages else None
    out = E.run_eval_v4(items, svc, chunks, pages, budget=budget, gold_pages=gold_pages,
                        on_item=lambda n, _: print(f"item {n}/{len(items)}", file=sys.stderr))
    labels = E.load_labels(args.labels)
    be = svc.backend
    m = E.all_metrics(out["rows"], out["top5_wall_ms"], labels, price_in=price_in, price_out=price_out,
                      num_ctx=getattr(be, "num_ctx", None), max_output=getattr(be, "max_output_tokens", None))
    meta = _meta(args, svc, info, cfg, frozen_sha, {"stopped": out["stopped"]})
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({"meta": meta, "metrics": m, "rows": out["rows"], "top5_wall_ms": out["top5_wall_ms"]},
                                         ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"label": meta["label"], "stopped": meta["stopped"], "status": m["status"]["status_counts"],
                      "role_accuracy_HM": m["roles"]["HM"]["role_accuracy"], "usage": m["usage"]["tokens"],
                      "cost_usd": m["usage"]["cost_usd"]}, ensure_ascii=False, indent=1))
    return 0


def cmd_rescore(args) -> int:
    """저장된 실행 결과의 지표를 같은 평가 코드로 다시 계산 (호출 없음). 원본 파일은 바꾸지 않음."""
    run = json.loads(Path(args.run).read_text(encoding="utf-8"))
    labels = E.load_labels(args.labels)
    g = run["meta"].get("generation") or {}
    m = E.all_metrics(run["rows"], run["top5_wall_ms"], labels, price_in=args.price_in, price_out=args.price_out,
                      num_ctx=g.get("num_ctx"), max_output=g.get("max_output_tokens"))
    res = {"run": args.run, "run_sha256": E.file_sha256(args.run), "labels_sha256": E.file_sha256(args.labels), "metrics": m}
    if args.out:
        if Path(args.out).exists():
            print(f"refuse to overwrite {args.out}", file=sys.stderr)
            return 2
        Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


def cmd_baseline_v3(args) -> int:
    """GPT v3 저장 응답(검증기 v3.1 상태 그대로)을 v4 지표로 재채점 (호출 없음)."""
    v3 = json.loads(Path(args.v3).read_text(encoding="utf-8"))
    rows = E.v3_rows_as_v4(v3["rows"])
    labels = E.load_labels(args.labels)
    m = E.all_metrics(rows, v3.get("top5_wall_ms") or [], labels, price_in=args.price_in, price_out=args.price_out)
    res = {"v3": args.v3, "v3_sha256": E.file_sha256(args.v3), "labels_sha256": E.file_sha256(args.labels),
           "note": "v3에는 역할 출력이 없음: ANSWERED를 TARGET_RECORD로 셈 → 불일치 재현율은 구조상 0", "metrics": m}
    if args.out:
        if Path(args.out).exists():
            print(f"refuse to overwrite {args.out}", file=sys.stderr)
            return 2
        Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


def cmd_judge_sheet(args) -> int:
    if Path(args.out).exists():
        print(f"refuse to overwrite {args.out}", file=sys.stderr)
        return 2
    run = json.loads(Path(args.run).read_text(encoding="utf-8"))
    n = E.write_judge_csv(run["rows"], E.load_labels(args.labels), args.out, run_label=run["meta"]["label"])
    print(f"judge sheet: {n} rows -> {args.out}", file=sys.stderr)
    return 0


def cmd_judge_metrics(args) -> int:
    with open(args.csv, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    print(json.dumps(E.judge_metrics(rows, total_documents=args.total), ensure_ascii=False, indent=1))
    return 0


def cmd_compare(args) -> int:
    a, b = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (args.a, args.b))
    print(json.dumps(E.compare_runs(a, b), ensure_ascii=False, indent=1))
    return 0


def cmd_contract(args) -> int:
    """동결 확인용: 계약 지문, 생성 설정, 코드·라벨·입력 해시 (호출 없음, DB 없음)."""
    print(json.dumps({"prompt_version": F.PROMPT_VERSION, "validator_version": F.VALIDATOR_VERSION,
                      "contract": F.contract_fingerprint(), "generation": B.GENERATION, "code_sha256": code_hashes(),
                      "labels_sha256": E.file_sha256(DEFAULT_LABELS)}, ensure_ascii=False, indent=1))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="rag_focus_eval.v4")
    sub = ap.add_subparsers(dest="cmd", required=True)
    fz = sub.add_parser("freeze-prompts")
    fz.add_argument("--input", required=True)
    fz.add_argument("--out", required=True)
    r = sub.add_parser("run")
    r.add_argument("--backend", choices=["openai", "ollama"], required=True)
    r.add_argument("--input", required=True)
    r.add_argument("--frozen-prompts", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--labels", default=str(DEFAULT_LABELS))
    r.add_argument("--gold-pages", default=str(DEFAULT_GOLD_PAGES))
    r.add_argument("--label")
    r.add_argument("--only")
    r.add_argument("--max-parallel", type=int)
    r.add_argument("--price-in", type=float)
    r.add_argument("--price-out", type=float)
    r.add_argument("--budget-usd", type=float)
    r.add_argument("--chars-per-token", type=float, default=1.0)
    for name in ("rescore", "baseline-v3"):
        p = sub.add_parser(name)
        p.add_argument("v3" if name == "baseline-v3" else "run")
        p.add_argument("--labels", default=str(DEFAULT_LABELS))
        p.add_argument("--price-in", type=float)
        p.add_argument("--price-out", type=float)
        p.add_argument("--out")
    j = sub.add_parser("judge-sheet")
    j.add_argument("run")
    j.add_argument("out")
    j.add_argument("--labels", default=str(DEFAULT_LABELS))
    jm = sub.add_parser("judge-metrics")
    jm.add_argument("csv")
    jm.add_argument("--total", type=int, default=190)
    c = sub.add_parser("compare")
    c.add_argument("a")
    c.add_argument("b")
    sub.add_parser("contract")
    args = ap.parse_args(argv)
    return {"freeze-prompts": cmd_freeze_prompts, "run": cmd_run, "rescore": cmd_rescore, "baseline-v3": cmd_baseline_v3,
            "judge-sheet": cmd_judge_sheet, "judge-metrics": cmd_judge_metrics, "compare": cmd_compare,
            "contract": cmd_contract}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
