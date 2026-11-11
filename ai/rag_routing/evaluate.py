r"""R1 Dev38 배치 라우팅 평가 (J0 Zero-shot / J1 Few-shot).

SIMULATION / NOT FOR REGULATORY USE. 연구·평가 실험이며 운영 RAG·QA·Context Checker·Release Gate에 연결하지 않습니다.

  $env:PYTHONPATH='ai;backend'
  # 1) 설정 고정 (한 번만, 덮어쓰지 않음)
  .\.venv\Scripts\python.exe -m rag_routing.evaluate freeze
  # 2) 계획 확인 (네트워크 호출 없음): 데이터 대조, 설정 재생성 비교, 호출 수
  .\.venv\Scripts\python.exe -m rag_routing.evaluate plan
  # 3) 실제 호출 (사용자 승인 후에만): --call-api와 고정 설정의 sha256이 둘 다 필요
  .\.venv\Scripts\python.exe -m rag_routing.evaluate run --call-api --sha256 <hex>

- 라벨·질문은 dataset.load_dev38이 원본과 대조한 값만 씁니다. 불일치하면 호출 전에 멈춥니다.
- 재시도 없음. 실패도 기록하고 다음 문항으로 넘어갑니다. API 키는 출력·기록하지 않습니다.
- 결과는 storage/rag/query-routing/r1-dev38-<UTC>/ 에 쓰고, 이미 있으면 덮어쓰지 않습니다.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys
import time

from rag_routing import route_one as R
from rag_routing.dataset import DatasetMismatch, RouteItem, load_dev38, sha256_lf
from rag_routing.experiments import CONFIG_PATH, EXPERIMENT_IDS, load_config, write_config

DS, EA = R.LABELS
FAILED = "FAILED"
AMBIGUOUS_IDS = ("G018",)
OUT_DIR = R.OUT_DIR


# ---------------------------------------------------------------- calls

def experiment_order(index: int, experiments=EXPERIMENT_IDS) -> tuple[str, ...]:
    return tuple(experiments) if index % 2 == 0 else tuple(reversed(experiments))


def questions_for(config: dict, experiment: str) -> dict:
    from typesafe_sdk import Choice
    return {config["common"]["question_name"]: Choice(instructions=config["experiments"][experiment]["instructions"],
                                                      criteria=dict(config["common"]["criteria"]))}


def classify(client, config: dict, experiment: str, item: RouteItem, call_order: int) -> dict:
    """Jev 1회 호출 → 기록 dict. 예외를 밖으로 던지지 않고 outcome으로 분류합니다."""
    from typesafe_sdk import (TypeSafeAPIConnectionError, TypeSafeAPIError, TypeSafeAPIResponseValidationError,
                              TypeSafeAPITimeoutError, TypeSafeError)
    rec = {"experiment": experiment, "query_id": item.query_id, "source_dataset": item.source_dataset,
           "expected": item.route, "predicted": None, "outcome": None, "confidence": None, "probabilities": None,
           "latency_ms": None, "model_response": None, "input_tokens": None, "output_tokens": None,
           "call_order": call_order, "error": None}
    name = config["common"]["question_name"]
    t0 = time.perf_counter()
    try:
        resp = client.system_one(item.query, questions_for(config, experiment))
        rec["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        rec.update(model_response=resp.model, input_tokens=resp.usage.input_tokens,
                   output_tokens=resp.usage.output_tokens)
        ans = resp.answers.get(name)
        if ans is None or getattr(ans, "type", None) != "choice":
            return _fail(rec, "PARSE_ERROR", "MissingAnswer", None, f"no choice answer for '{name}'")
        rec.update(confidence=ans.confidence, probabilities=dict(ans.probabilities or {}))
        if ans.choice not in R.LABELS:
            return _fail(rec, "PARSE_ERROR", "UnexpectedLabel", None, f"label {ans.choice!r} outside {R.LABELS}")
        rec["predicted"] = ans.choice
        rec["outcome"] = outcome(item.route, ans.choice)
        return rec
    except TypeSafeError as exc:
        rec["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        if isinstance(exc, TypeSafeAPITimeoutError):
            kind = "TIMEOUT"
        elif isinstance(exc, TypeSafeAPIConnectionError):
            kind = "CONNECTION_ERROR"
        elif isinstance(exc, TypeSafeAPIResponseValidationError):
            kind = "PARSE_ERROR"
        elif isinstance(exc, TypeSafeAPIError):
            kind = "API_ERROR"
        else:
            kind = "API_ERROR"
        return _fail(rec, kind, type(exc).__name__, getattr(exc, "status", None), str(exc)[:300])


def _fail(rec, kind, etype, status, message):
    rec.update(predicted=None, outcome=kind, error={"type": etype, "status": status, "message": message})
    return rec


def outcome(expected: str, predicted: str) -> str:
    if predicted == expected:
        return "CORRECT"
    return "FALSE_EVIDENCE" if expected == DS else "MISSED_EVIDENCE"


def run_all(items: list[RouteItem], config: dict, client, experiments=EXPERIMENT_IDS) -> list[dict]:
    records, n = [], 0
    for i, item in enumerate(items):
        for exp in experiment_order(i, experiments):
            n += 1
            records.append(classify(client, config, exp, item, n))
    return records


# ---------------------------------------------------------------- metrics (pure)

def percentile(values, q: float):
    """선형 보간 백분위 (numpy 기본 방식과 같음). 값이 없으면 None."""
    xs = sorted(values)
    if not xs:
        return None
    pos = (len(xs) - 1) * q / 100
    lo, hi = math.floor(pos), math.ceil(pos)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (pos - lo), 1)


def classification(pairs) -> dict:
    """pairs = [(expected, predicted|None)]. None은 실패(어느 클래스로도 예측하지 않음)."""
    out = {"n": len(pairs), "correct": sum(e == p for e, p in pairs)}
    out["accuracy"] = round(out["correct"] / len(pairs), 4) if pairs else None
    per = {}
    for lab in R.LABELS:
        tp = sum(e == lab and p == lab for e, p in pairs)
        predicted = sum(p == lab for _, p in pairs)
        support = sum(e == lab for e, _ in pairs)
        prec = tp / predicted if predicted else 0.0
        rec = tp / support if support else 0.0
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
        per[lab] = {"precision": round(prec, 4), "recall": round(rec, 4), "f1": round(f1, 4),
                    "support": support, "predicted": predicted, "tp": tp}
    out["per_class"] = per
    out["macro_f1"] = round(sum(v["f1"] for v in per.values()) / len(per), 4) if pairs else None
    return out


def summarize(records: list[dict], experiment: str) -> dict:
    rs = [r for r in records if r["experiment"] == experiment]
    strict = classification([(r["expected"], r["predicted"]) for r in rs])
    answered = classification([(r["expected"], r["predicted"]) for r in rs if r["predicted"] is not None])
    cm = {e: {DS: 0, EA: 0, FAILED: 0} for e in R.LABELS}
    for r in rs:
        cm[r["expected"]][r["predicted"] or FAILED] += 1
    lat_all = [r["latency_ms"] for r in rs if r["latency_ms"] is not None]
    lat_ok = [r["latency_ms"] for r in rs if r["predicted"] is not None and r["latency_ms"] is not None]
    models = sorted({r["model_response"] for r in rs if r["model_response"]})
    tok_in = [r["input_tokens"] for r in rs if r["input_tokens"] is not None]
    tok_out = [r["output_tokens"] for r in rs if r["output_tokens"] is not None]
    outcomes = {}
    for r in rs:
        outcomes[r["outcome"]] = outcomes.get(r["outcome"], 0) + 1
    return {
        "experiment": experiment, "calls": len(rs),
        "strict": strict, "answered": answered, "confusion_matrix": cm, "outcomes": outcomes,
        "failures": {k: outcomes.get(k, 0) for k in ("TIMEOUT", "CONNECTION_ERROR", "API_ERROR", "PARSE_ERROR")},
        "latency_ms": {"all": _lat(lat_all), "answered": _lat(lat_ok)},
        "tokens": {"input_total": sum(tok_in) if tok_in else None, "output_total": sum(tok_out) if tok_out else None,
                   "calls_reporting": min(len(tok_in), len(tok_out))},
        "cost": None,
        "models": models, "model_consistent": len(models) <= 1,
        "ambiguous": {r["query_id"]: {k: r[k] for k in ("expected", "predicted", "outcome", "confidence")}
                      for r in rs if r["query_id"] in AMBIGUOUS_IDS},
        "items": [{k: r[k] for k in ("query_id", "source_dataset", "expected", "predicted", "outcome", "confidence")}
                  for r in rs],
    }


def _lat(xs):
    return {"n": len(xs), "p50": percentile(xs, 50), "p95": percentile(xs, 95),
            "mean": round(sum(xs) / len(xs), 1) if xs else None, "max": max(xs) if xs else None}


def compare(records: list[dict], a: str = "J0", b: str = "J1") -> dict:
    by = {(r["experiment"], r["query_id"]): r["outcome"] == "CORRECT" for r in records}
    ids = sorted({q for e, q in by if e == a} & {q for e, q in by if e == b})
    cells = {"both_correct": [], f"only_{a}": [], f"only_{b}": [], "both_wrong": []}
    for q in ids:
        x, y = by[(a, q)], by[(b, q)]
        key = "both_correct" if x and y else f"only_{a}" if x else f"only_{b}" if y else "both_wrong"
        cells[key].append(q)
    return {"pairs": len(ids), **{k: {"n": len(v), "query_ids": v} for k, v in cells.items()}}


def report(records: list[dict], experiments=EXPERIMENT_IDS) -> dict:
    out = {"summary": {e: summarize(records, e) for e in experiments}}
    if set(experiments) >= {"J0", "J1"}:
        out["comparison"] = compare(records)
    return out


# ---------------------------------------------------------------- CLI

def plan(config: dict, items: list[RouteItem], experiments=EXPERIMENT_IDS) -> dict:
    return {"marker": R.MARKER, "dry_run": True, "config_version": config["version"],
            "experiments": {e: {"prompt_sha256": config["experiments"][e]["prompt_sha256"]} for e in experiments},
            "items": len(items), "counts": {lab: sum(i.route == lab for i in items) for lab in R.LABELS},
            "calls": len(items) * len(experiments), "model_requested": config["common"]["model_requested"],
            "retry": config["common"]["retry"], "timeout_s": config["common"]["timeout_s"]}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="R1 Dev38 Jev routing batch evaluation (J0/J1)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("freeze")
    for name in ("plan", "run"):
        s = sub.add_parser(name)
        s.add_argument("--config", type=Path, default=CONFIG_PATH)
        s.add_argument("--experiments", nargs="+", default=list(EXPERIMENT_IDS), choices=list(EXPERIMENT_IDS))
        s.add_argument("--env-file", type=Path, default=R.ENV_FILE)
        s.add_argument("--out", type=Path, default=OUT_DIR)
    sub.choices["run"].add_argument("--call-api", action="store_true")
    sub.choices["run"].add_argument("--sha256", help="고정 설정 파일의 sha256 (LF 정규화)")
    args = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    if args.cmd == "freeze":
        print(write_config())
        return 0
    try:
        config = load_config(args.config)
        items, _ = load_dev38()
    except (DatasetMismatch, ValueError, FileNotFoundError) as exc:
        print(f"STOP: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    info = plan(config, items, args.experiments)
    info["config_sha256_lf"] = sha256_lf(args.config)
    if args.cmd == "plan" or not args.call_api:
        info["api_key_present"] = R.load_api_key(args.env_file) is not None
        print(json.dumps(info, ensure_ascii=False, indent=1))
        return 0
    if args.sha256 != info["config_sha256_lf"]:
        print("STOP: --sha256 does not match the frozen config", file=sys.stderr)
        return 2
    api_key = R.load_api_key(args.env_file)
    if api_key is None:
        print(f"STOP: {R.API_KEY_NAME} not found in {args.env_file}", file=sys.stderr)
        return 2
    out_dir = args.out / f"r1-dev38-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    if out_dir.exists():
        print(f"STOP: {out_dir} exists", file=sys.stderr)
        return 2
    records = execute(items, config, api_key, args.experiments)
    result = {"marker": R.MARKER, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "config_version": config["version"], "config_sha256_lf": info["config_sha256_lf"],
              "experiments": list(args.experiments), "records": records, **report(records, args.experiments)}
    write_result(out_dir, result, api_key)
    print(json.dumps({e: {k: result["summary"][e]["strict"][k] for k in ("accuracy", "macro_f1")}
                      | {"failures": result["summary"][e]["failures"]} for e in args.experiments},
                     ensure_ascii=False, indent=1))
    print(f"saved: {out_dir}", file=sys.stderr)
    return 0


def execute(items, config, api_key, experiments=EXPERIMENT_IDS, transport=None) -> list[dict]:
    from typesafe_sdk import TypeSafeClient
    common = config["common"]
    with TypeSafeClient(api_key=api_key, model=common["model_requested"], base_url=common["base_url"],
                        timeout=common["timeout_s"], retry=R.no_retry(), transport=transport) as client:
        return run_all(items, config, client, experiments)


def write_result(out_dir: Path, result: dict, api_key: str | None) -> None:
    text = json.dumps(result, ensure_ascii=False, indent=1)
    if api_key and api_key in text:
        raise RuntimeError("API key leaked into the result; refusing to write it")
    out_dir.mkdir(parents=True, exist_ok=False)
    (out_dir / "results.json").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
