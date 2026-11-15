"""Document Focus 비교 실행기. 사용법·전제: README.md. 결과 파일(요약·인용 포함)은 ``/storage`` 아래에 두고 커밋하지 않습니다.

    # 1) 비용·입력 크기 추정 (모델 호출 없음, 네트워크 없음)
    python -m rag_focus_eval.cli run --backend dry-run --input ai/rag_focus_eval/data/focus_eval_input_v1.json --out storage/rag/focus/dry.json
    # 2) Qwen (로컬 Ollama)
    python -m rag_focus_eval.cli run --backend ollama  ... --out storage/rag/focus/qwen.json
    # 3) GPT — contracts §0-3 개정 + EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER=approved 일 때만. 단가·상한 필수
    python -m rag_focus_eval.cli run --backend openai --price-in <USD/1M> --price-out <USD/1M> --budget-usd 1.0 ... --out storage/rag/focus/gpt.json
    # 4) 비교 (입력 해시·프롬프트·코퍼스 지문이 같아야 함)
    python -m rag_focus_eval.cli compare storage/rag/focus/qwen.json storage/rag/focus/gpt.json

환경변수(운영과 같음): DATABASE_URL(읽기 전용으로 엶), DOCUMENT_STORAGE_PATH, SEARCH_CORPUS_MODEL_TAG,
SEARCH_CORPUS_CHUNKER_VERSION, 그리고 백엔드별 EVIDENCE_ANSWER_LOCAL_URL(ollama) / OPENAI_API_KEY·EVIDENCE_FOCUS_*(openai).
키·질문·본문·요약은 화면에 출력하지 않습니다 (지표만).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

import csv

from rag_focus_eval.evaluate import (compare, file_sha256, metrics, review_metrics, run_eval, schema_fingerprint,
                                     write_review_csv)
from rag_service.answer import Completion
from rag_service.document_focus import (BACKEND_ENV, NOT_FOUND, PROMPT_VERSION, VALIDATOR_VERSION, DocumentFocusService,
                                        focus_service_from_env)

DEFAULT_GOLD_QUOTES = Path(__file__).parent / "data" / "focus_eval_gold_quotes_v1.json"
DEFAULT_GOLD_PAGES = Path(__file__).parent / "data" / "focus_eval_gold_pages_v1.json"


class DryRunBackend:
    """[ESTIMATE ONLY] 모델을 부르지 않고 보낼 프롬프트 크기만 셉니다. 항상 NOT_FOUND (지표는 의미 없음)."""
    runs_locally, model = True, "dry-run"

    def __init__(self):
        self.prompt_chars: list[int] = []

    def complete(self, system, user, schema):
        self.prompt_chars.append(len(system) + len(user))
        raw = {"requirements": [], "summary_sentences": [], "answer_scope": NOT_FOUND}
        return Completion(json.dumps(raw), "stop", None, self.model, None, None)


def estimate_usd(prompt_chars: list[int], chars_per_token: float, max_output_tokens: int, price_in: float,
                 price_out: float) -> float:
    """보수적 상한 추정: 입력 = 글자 수 / chars_per_token, 출력 = 호출 수 × 출력 상한."""
    tokens_in = sum(prompt_chars) / chars_per_token
    tokens_out = len(prompt_chars) * max_output_tokens
    return round(tokens_in * price_in / 1e6 + tokens_out * price_out / 1e6, 4)


def _runtime():
    """운영과 같은 코퍼스(현재 행, 같은 태그·청커 버전)와 페이지 원문. DB는 읽기 전용 연결."""
    from sqlalchemy import create_engine
    from app.search.runtime import document_locator  # noqa: E402 — puts ai/ on the path too
    from app.governance.file_access import FILES_DIR_ENV
    from rag_service.compat import CorpusConfig
    from rag_service.corpus import load_operational_corpus
    from rag_service.pages import StoredPdfPageSource

    url = os.environ.get("DATABASE_URL", "").strip()
    files_dir = os.environ.get(FILES_DIR_ENV, "").strip()
    if not url or not files_dir:
        raise SystemExit("DATABASE_URL and DOCUMENT_STORAGE_PATH are required")
    cfg = CorpusConfig.from_env()
    engine = create_engine(url, connect_args={"options": "-c default_transaction_read_only=on"})
    corpus, info = load_operational_corpus(engine, cfg.model_tag, cfg.chunker_version)
    return corpus.chunks, StoredPdfPageSource(files_dir, document_locator(engine)), cfg, info


def _service(args, env) -> tuple[DocumentFocusService, DryRunBackend | None]:
    if args.backend == "dry-run":
        be = DryRunBackend()
        return DocumentFocusService(be, backend_name="dry-run"), be
    svc = focus_service_from_env({**env, BACKEND_ENV: args.backend})  # 운영과 같은 구성 함수 (승인 스위치 포함)
    if svc is None:
        raise SystemExit(f"backend {args.backend!r} is not configured (see README: env variables)")
    return svc, None


def select_items(items, only):
    """--only "G054#1,G056#1" → 입력 순서를 유지한 채 그 Action Item만. 없는 항목을 주면 오류 (조용히 건너뛰지 않음)."""
    if not only:
        return items
    want = [w.strip() for w in only.split(",") if w.strip()]
    picked = [i for i in items if f"{i['candidate_id']}#{i['item_no']}" in want]
    missing = [w for w in want if w not in {f"{i['candidate_id']}#{i['item_no']}" for i in picked}]
    if missing:
        raise SystemExit(f"unknown items: {missing}")
    return picked


def cmd_run(args) -> int:
    items = select_items(json.loads(Path(args.input).read_text(encoding="utf-8"))["items"], args.only)
    chunks, pages, cfg, info = _runtime()
    env = dict(os.environ)
    svc, dry = _service(args, env)
    if not svc.transfer_allowed():
        # 외부 백엔드 + 승인 없음: 문서 본문을 보내지 않고 바로 멈춤 (UNAVAILABLE 190건을 만들 필요도 없음)
        print("BLOCKED: external document transfer is not approved (contracts §0-3). No model was called.", file=sys.stderr)
        return 2
    budget = None
    if args.backend == "openai":
        if args.price_in is None or args.price_out is None or args.budget_usd is None:
            print("openai needs --price-in, --price-out and --budget-usd", file=sys.stderr)
            return 2
        probe_svc, probe = _service(argparse.Namespace(backend="dry-run"), env)
        run_eval(items, probe_svc, chunks, pages, limit=args.limit)  # 로컬에서 프롬프트 크기만 (네트워크 없음)
        est = estimate_usd(probe.prompt_chars, args.chars_per_token, svc.backend.max_output_tokens, args.price_in, args.price_out)
        print(f"estimate: calls={len(probe.prompt_chars)} prompt_chars={sum(probe.prompt_chars)} upper_bound_usd={est}")
        if est > args.budget_usd:
            print(f"STOP: estimate {est} > budget {args.budget_usd}. No model was called.", file=sys.stderr)
            return 3

        def budget(rows):
            spent = metrics(rows, [0], price_in_per_m=args.price_in, price_out_per_m=args.price_out)["cost_usd"] or 0
            return spent < args.budget_usd
    gold_quotes = json.loads(Path(args.gold_quotes).read_text(encoding="utf-8"))["quotes"] if args.gold_quotes else None
    gold_pages = json.loads(Path(args.gold_pages).read_text(encoding="utf-8"))["pages"] if args.gold_pages else None
    out = run_eval(items, svc, chunks, pages, limit=args.limit, budget=budget, gold_quotes=gold_quotes, gold_pages=gold_pages,
                   on_item=lambda n, _: print(f"item {n}/{len(items[:args.limit] if args.limit else items)}", file=sys.stderr))
    meta = {
        "label": args.label or f"{args.backend}:{svc.model}", "backend": args.backend, "model": svc.model,
        "input": str(args.input), "input_sha256": file_sha256(args.input), "prompt_version": PROMPT_VERSION,
        "validator_version": VALIDATOR_VERSION,
        "schema": schema_fingerprint(), "corpus_fingerprint": info.fingerprint, "model_tag": cfg.model_tag,
        "chunker_version": cfg.chunker_version, "max_parallel": svc.max_parallel,
        "max_output_tokens": getattr(svc.backend, "max_output_tokens", None), "limit": args.limit,
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "stopped": out["stopped"],
        "gold_quotes_sha256": file_sha256(args.gold_quotes) if args.gold_quotes else None,
        "gold_pages_sha256": file_sha256(args.gold_pages) if args.gold_pages else None,
    }
    if dry is not None:
        meta["prompt_chars_total"], meta["prompt_chars_calls"] = sum(dry.prompt_chars), len(dry.prompt_chars)
    m = metrics(out["rows"], out["top5_wall_ms"], price_in_per_m=args.price_in, price_out_per_m=args.price_out)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({"meta": meta, "metrics": m, "rows": out["rows"],
                                          "top5_wall_ms": out["top5_wall_ms"]}, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.review_csv:
        n = write_review_csv(out["rows"], args.review_csv)
        print(f"review sheet: {n} rows -> {args.review_csv}", file=sys.stderr)
    print(json.dumps({"meta": {k: meta[k] for k in ("label", "model", "stopped")}, "metrics": m}, ensure_ascii=False, indent=1))
    return 0


def cmd_compare(args) -> int:
    a, b = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (args.a, args.b))
    print(json.dumps(compare(a, b), ensure_ascii=False, indent=1))
    return 0


def cmd_review(args) -> int:
    """사람이 채운 검토표 → Summary Groundedness·Relevance, 검증기 오탐·정상 차단."""
    with open(args.csv, encoding="utf-8-sig", newline="") as f:
        print(json.dumps(review_metrics(list(csv.DictReader(f))), ensure_ascii=False, indent=1))
    return 0


def cmd_review_sheet(args) -> int:
    """저장된 실행 결과(JSON) → 우선순위 순 검토표 CSV. 모델·네트워크 호출 없음. 사람 칸은 UNREVIEWED."""
    rows = json.loads(Path(args.run).read_text(encoding="utf-8"))["rows"]
    n = write_review_csv(rows, args.out)
    print(f"review sheet: {n} rows -> {args.out}", file=sys.stderr)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="rag_focus_eval")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--backend", choices=["dry-run", "ollama", "openai"], required=True)
    r.add_argument("--input", required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--label")
    r.add_argument("--limit", type=int)
    r.add_argument("--only", help="쉼표로 구분한 Action Item (예: G054#1,G056#1) — 입력 파일은 그대로, 이 항목만 실행")
    r.add_argument("--price-in", type=float, help="USD per 1M input tokens (확인한 단가)")
    r.add_argument("--price-out", type=float, help="USD per 1M output tokens (확인한 단가)")
    r.add_argument("--budget-usd", type=float, help="openai: 추정 상한이 넘으면 시작 안 함, 실제 비용이 넘으면 중단")
    r.add_argument("--chars-per-token", type=float, default=1.0, help="추정용 (한국어 보수적 1.0)")
    r.add_argument("--gold-quotes", default=str(DEFAULT_GOLD_QUOTES), help="근거 커버리지 채점용 Gold 근거 인용문")
    r.add_argument("--gold-pages", default=str(DEFAULT_GOLD_PAGES), help="출처 페이지 채점용 Gold 근거 페이지")
    r.add_argument("--review-csv", help="사람 검토표(요약 근거성·관련성·검증기 판정) 저장 경로 — /storage 아래 권장")
    c = sub.add_parser("compare")
    c.add_argument("a")
    c.add_argument("b")
    v = sub.add_parser("review")
    v.add_argument("csv")
    s = sub.add_parser("review-sheet", help="저장된 실행 결과로 검토표만 다시 만듦 (호출 없음)")
    s.add_argument("run")
    s.add_argument("out")
    args = ap.parse_args(argv)
    return {"run": cmd_run, "compare": cmd_compare, "review": cmd_review, "review-sheet": cmd_review_sheet}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
