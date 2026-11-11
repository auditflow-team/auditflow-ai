r"""R1 Dev38 비교: R0(규칙) · J0/J1(Jev, 기존 결과) · G0(GPT-4o-mini). SIMULATION / NOT FOR REGULATORY USE.

  $env:PYTHONPATH='ai;backend'
  python -m rag_routing.baselines freeze                     # 설정 고정 (덮어쓰지 않음)
  python -m rag_routing.baselines plan                       # 호출 없음: 대조·키 존재·SDK·최대 비용
  python -m rag_routing.baselines run-r0                     # 로컬 규칙 라우터 (외부 API 없음)
  python -m rag_routing.baselines run-g0 --call-api --sha256 <설정 sha256>   # OpenAI 38회 (승인 후)
  python -m rag_routing.baselines compare --r0 <r0 results.json> --g0 <g0 results.json>

- Jev J0/J1 결과 JSON과 설정은 읽기만 하고, 정해 둔 sha256과 다르면 멈춥니다.
- 질문·라벨은 dataset.load_dev38(원본 대조)만 씁니다. Holdout22는 쓰지 않습니다.
- 지표·결과 유형·실패 처리는 evaluate(J0/J1)와 같은 함수를 그대로 씁니다(실패 = 오답).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from math import comb
from pathlib import Path
import sys
import time

from rag_routing import evaluate as E
from rag_routing import openai_router as G
from rag_routing import route_one as R
from rag_routing import rule_router as RR
from rag_routing.dataset import LABELS_PATH, ROOT, DatasetMismatch, load_dev38, sha256_lf
from rag_routing.experiments import CONFIG_PATH as JEV_CONFIG_PATH, canonical, load_config as load_jev_config

CONFIG_PATH = ROOT / "ai" / "rag_routing" / "experiments" / "r1_dev38_baselines_v1.json"
VERSION = "r1-dev38-baselines-v1"
JEV_CONFIG_SHA256_LF = "be1810bb8bf904815957c054690b5ed4d2346f5c7fb4abfa94ebd89587ef488f"
JEV_RESULTS = ROOT / "storage" / "rag" / "query-routing" / "r1-dev38-20261111T052008Z" / "results.json"
JEV_RESULTS_SHA256 = "ba603717a89b52465fa8b7f85d96d4d89e6b01bcd2dd679c231a044b1325082e"  # raw bytes as written
JEV_PRICE = {"input_per_btok": 42.0, "output": 0.0, "source": "https://docs.typesafe.ai/models", "checked": "2026-11-11"}
G0_MODEL = "gpt-4o-mini-2024-07-18"
G0_PRICE = {"tier": "Standard", "input_per_mtok": 0.15, "cached_input_per_mtok": 0.075, "output_per_mtok": 0.60,
            "currency": "USD", "source": "https://developers.openai.com/api/docs/pricing", "checked": "2026-11-11"}
ARMS = ("R0", "J0", "J1", "G0")
PAIRS = (("J0", "G0"), ("J0", "J1"), ("R0", "J0"), ("R0", "G0"))
OUT_DIR = R.OUT_DIR


def sha256_raw(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ---------------------------------------------------------------- config

def build_config() -> dict:
    jev = load_jev_config(JEV_CONFIG_PATH)
    instructions, criteria = jev["experiments"]["J0"]["instructions"], jev["common"]["criteria"]
    system = G.system_prompt(instructions, criteria)
    from importlib.metadata import version
    return {
        "marker": R.MARKER, "version": VERSION,
        "purpose": "Dev38 라우팅: 규칙 기준선(R0)·GPT-4o-mini(G0)를 Jev J0/J1 기존 결과와 같은 지표로 비교",
        "data": {"labels_file": "ai/rag_routing/labels/route_labels_dev38_v1.json",
                 "labels_sha256_lf": sha256_lf(LABELS_PATH), "items": "Dev38 (DS 30 / EA 8)",
                 "excluded": jev["data"]["excluded"]},
        "jev_baseline": {
            "config": "ai/rag_routing/experiments/r1_dev38_j0_j1_v1.json", "config_sha256_lf": JEV_CONFIG_SHA256_LF,
            "results": "storage/rag/query-routing/r1-dev38-20261111T052008Z/results.json",
            "results_sha256": JEV_RESULTS_SHA256, "run_at_utc": "2026-11-11T05:20Z",
            "representative": "J0",
            "representative_note": "J0 37/38 · Macro-F1 0.9622로 J1(36/38)보다 단순·저비용이라 대표 후보로 선정. "
                                   "J0·J1 차이는 1문항(G004)이며 McNemar 정확검정 p = 1.0으로 통계적으로 유의한 우위가 아님",
            "price": JEV_PRICE},
        "r0": {"version": RR.VERSION, "rules": RR.describe(), "source_sha256_lf": sha256_lf(Path(RR.__file__)),
               "note": "외부 API 없음. 문항 ID·정답 라벨·오류 문항 참조 규칙 없음. 작성자는 Dev38을 본 상태(점수 낙관 가능)"},
        "g0": {"provider": "openai", "sdk": "openai", "sdk_version": version("openai"), "api": "chat.completions",
               "model": G0_MODEL,
               "model_status": "Deprecated (default snapshot of gpt-4o-mini). Shutdown 2027-01-14, replacement gpt-6-luna "
                               "(https://developers.openai.com/api/docs/deprecations, checked 2026-11-11)",
               "temperature": 0, "max_tokens": 20, "max_retries": 0, "timeout_s": jev["common"]["timeout_s"],
               "response_format": G.SCHEMA, "system_prompt": system,
               "system_prompt_sha256": hashlib.sha256(system.encode("utf-8")).hexdigest(),
               "instructions_source": "Jev J0 고정 설정의 experiments.J0.instructions 와 common.criteria 원문",
               "provider_format_difference": ["criteria를 system 메시지 안에 '- LABEL: 설명' 목록으로 나열",
                                              f"출력 안내 1문장 추가: {G.OUTPUT_NOTE}",
                                              "Jev는 Choice(instructions, criteria) 필드로 전달, 확률·confidence 제공. "
                                              "G0는 JSON Schema enum으로 강제하고 confidence 없음"],
               "price": G0_PRICE,
               "cost_note": "cost_usd = 입력 토큰 × 입력 단가 + 출력 토큰 × 출력 단가 (캐시 할인 미반영 = 상한). API 응답에 비용 필드 없음"},
        "latency_conditions": [
            "J0/J1: 2026-11-11 05:20Z 실행, G0: 별도 시점 실행 — 시간대·네트워크 상태·제공자 부하가 다름",
            "모두 같은 PC·같은 네트워크(Windows 11)에서 실행. 클라이언트 1개를 재사용하고 호출 1회 전후로만 측정",
            "제공자·엔드포인트가 다름(api.typesafe.ai vs api.openai.com): 지연 차이는 모델 속도만이 아님",
            "J0/J1은 두 실험군을 번갈아 호출, G0는 단독 순차 호출",
            "R0는 프로세스 안 정규식 실행(네트워크 없음) — 원격 호출 지연과 비교 대상 아님",
            "1회 측정, 반복 없음. 운영 응답 시간이 아님"],
        "metrics": "evaluate.summarize와 동일 (strict: 실패 = 오답). 대응표본: McNemar 정확검정(이항, 양측)",
    }


def write_config(out: Path = CONFIG_PATH) -> str:
    if out.exists():
        raise FileExistsError(f"{out} exists; a frozen config is never rewritten")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(build_config(), ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return sha256_lf(out)


def load_config(path: Path = CONFIG_PATH) -> dict:
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    if canonical(config) != canonical(build_config()):
        raise ValueError("frozen baselines config differs from the one built from the current code/inputs")
    return config


# ---------------------------------------------------------------- runs

def run_r0(items) -> list[dict]:
    out = []
    for n, item in enumerate(items, start=1):
        t0 = time.perf_counter()
        d = RR.classify(item.query)
        ms = round((time.perf_counter() - t0) * 1000, 4)
        out.append({"experiment": "R0", "query_id": item.query_id, "source_dataset": item.source_dataset,
                    "expected": item.route, "predicted": d.route, "outcome": E.outcome(item.route, d.route),
                    "confidence": None, "probabilities": None, "latency_ms": ms, "model_response": RR.VERSION,
                    "input_tokens": None, "output_tokens": None, "call_order": n, "error": None,
                    "rule": d.rule, "matched": d.matched})
    return out


def max_cost_g0(items, g0: dict) -> dict:
    """엄밀한 상한: BPE 토큰 수 ≤ UTF-8 바이트 수(메시지 오버헤드 16토큰/호출 가산), 출력 ≤ max_tokens."""
    sys_bytes = len(g0["system_prompt"].encode("utf-8"))
    tok_in = sum(sys_bytes + len(i.query.encode("utf-8")) + 16 for i in items)
    tok_out = g0["max_tokens"] * len(items)
    return {"calls": len(items), "input_tokens_upper": tok_in, "output_tokens_upper": tok_out,
            "usd_upper": round(G.cost_usd(tok_in, tok_out, g0["price"]), 6)}


# ---------------------------------------------------------------- comparison (pure)

def mcnemar_exact(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(comb(n, k) for k in range(min(b, c) + 1)) / 2 ** n
    return round(min(1.0, 2 * tail), 4)


def paired(records_a, records_b) -> dict:
    a = {r["query_id"]: r["outcome"] == "CORRECT" for r in records_a}
    b = {r["query_id"]: r["outcome"] == "CORRECT" for r in records_b}
    ids = sorted(a.keys() & b.keys())
    only_a = [q for q in ids if a[q] and not b[q]]
    only_b = [q for q in ids if b[q] and not a[q]]
    return {"pairs": len(ids), "both_correct": sum(a[q] and b[q] for q in ids),
            "both_wrong": [q for q in ids if not a[q] and not b[q]],
            "only_first_correct": only_a, "only_second_correct": only_b,
            "mcnemar_exact_p": mcnemar_exact(len(only_a), len(only_b))}


def arm_cost(arm: str, records) -> dict:
    tin = sum(r["input_tokens"] or 0 for r in records)
    tout = sum(r["output_tokens"] or 0 for r in records)
    if arm == "R0":
        return {"usd": 0.0, "basis": "로컬 실행"}
    if arm in ("J0", "J1"):
        return {"usd": round(tin * JEV_PRICE["input_per_btok"] / 1e9, 8), "input_tokens": tin, "output_tokens": tout,
                "basis": "보고된 입력 토큰 × 공식 단가 $42/Btok (출력 무료). 응답에 비용 필드 없음"}
    costs = [r.get("cost_usd") for r in records]
    return {"usd": round(sum(c for c in costs if c is not None), 8), "input_tokens": tin, "output_tokens": tout,
            "cached_input_tokens": sum(r.get("cached_input_tokens") or 0 for r in records),
            "calls_with_cost": sum(c is not None for c in costs),
            "basis": "보고된 토큰 × 공식 Standard 단가 (캐시 할인 미반영 상한)"}


def build_comparison(by_arm: dict[str, list[dict]]) -> dict:
    summary = {}
    for arm, recs in by_arm.items():
        s = E.summarize(recs, arm)
        s["cost"] = arm_cost(arm, recs)
        summary[arm] = s
    pairs = {f"{a}_vs_{b}": paired(by_arm[a], by_arm[b]) for a, b in PAIRS if a in by_arm and b in by_arm}
    return {"summary": summary, "paired": pairs}


def load_jev_records() -> list[dict]:
    if sha256_raw(JEV_RESULTS) != JEV_RESULTS_SHA256:
        raise ValueError("Jev J0/J1 results file changed; refusing to compare")
    return json.loads(JEV_RESULTS.read_text(encoding="utf-8"))["records"]


# ---------------------------------------------------------------- CLI

def _write(kind: str, out_root: Path, payload: dict, secret: str | None = None) -> Path:
    out_dir = out_root / f"{kind}-dev38-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    E.write_result(out_dir, payload, secret)
    return out_dir / "results.json"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="R1 Dev38 baselines: R0 rule router, G0 GPT-4o-mini, comparison")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("freeze")
    for name in ("plan", "run-r0", "run-g0", "compare"):
        s = sub.add_parser(name)
        s.add_argument("--env-file", type=Path, default=R.ENV_FILE)
        s.add_argument("--out", type=Path, default=OUT_DIR)
    sub.choices["run-g0"].add_argument("--call-api", action="store_true")
    sub.choices["run-g0"].add_argument("--sha256")
    sub.choices["compare"].add_argument("--r0", type=Path, required=True)
    sub.choices["compare"].add_argument("--g0", type=Path, required=True)
    args = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    if args.cmd == "freeze":
        print(write_config())
        return 0
    try:
        config = load_config()
        items, _ = load_dev38()
        # The Jev result JSON is a local, git-ignored artifact: only `compare` needs it (and verifies its hash).
        jev_records = load_jev_records() if args.cmd == "compare" else None
    except (DatasetMismatch, ValueError, FileNotFoundError) as exc:
        print(f"STOP: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    config_sha = sha256_lf(CONFIG_PATH)
    head = {"marker": R.MARKER, "config_version": config["version"], "config_sha256_lf": config_sha,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}

    if args.cmd == "plan" or (args.cmd == "run-g0" and not args.call_api):
        print(json.dumps({**head, "dry_run": True, "items": len(items),
                          "jev_results_present": JEV_RESULTS.exists(),
                          "g0_model": config["g0"]["model"], "openai_sdk": config["g0"]["sdk_version"],
                          "openai_key_present": G.load_api_key(args.env_file) is not None,
                          "g0_max_cost": max_cost_g0(items, config["g0"])}, ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "run-r0":
        records = run_r0(items)
        path = _write("r0", args.out, {**head, "records": records, **E.report(records, ("R0",))})
        print(json.dumps(E.summarize(records, "R0")["strict"], ensure_ascii=False))
        print(f"saved: {path}", file=sys.stderr)
        return 0
    if args.cmd == "run-g0":
        if args.sha256 != config_sha:
            print("STOP: --sha256 does not match the frozen baselines config", file=sys.stderr)
            return 2
        key = G.load_api_key(args.env_file)
        if key is None:
            print(f"STOP: {G.API_KEY_NAME} not found in {args.env_file}", file=sys.stderr)
            return 2
        with G.make_client(key, config["g0"]) as client:
            records = G.run_all(items, config["g0"], client)
        path = _write("g0", args.out, {**head, "records": records, **E.report(records, ("G0",))}, key)
        s = E.summarize(records, "G0")
        print(json.dumps({"strict": {k: s["strict"][k] for k in ("accuracy", "macro_f1")}, "failures": s["failures"],
                          "models": s["models"], "cost": arm_cost("G0", records)}, ensure_ascii=False, indent=1))
        print(f"saved: {path}", file=sys.stderr)
        return 0
    # compare
    r0 = json.loads(args.r0.read_text(encoding="utf-8"))["records"]
    g0 = json.loads(args.g0.read_text(encoding="utf-8"))["records"]
    by_arm = {"R0": r0, "J0": [r for r in jev_records if r["experiment"] == "J0"],
              "J1": [r for r in jev_records if r["experiment"] == "J1"], "G0": g0}
    if any(len(v) != len(items) for v in by_arm.values()):
        print("STOP: every arm must have one record per Dev38 item", file=sys.stderr)
        return 2
    result = {**head, "inputs": {"r0": str(args.r0), "r0_sha256": sha256_raw(args.r0), "g0": str(args.g0),
                                 "g0_sha256": sha256_raw(args.g0), "jev": str(JEV_RESULTS),
                                 "jev_sha256": JEV_RESULTS_SHA256}, **build_comparison(by_arm)}
    path = _write("compare", args.out, result)
    print(f"saved: {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
