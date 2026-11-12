r"""교차 표현 v1(26문항) 스트레스 테스트: R0 · J0 · G0. SIMULATION / NOT FOR REGULATORY USE.

  $env:PYTHONPATH='ai;backend'
  python -m rag_routing.cross_eval freeze
  python -m rag_routing.cross_eval plan                                  # 호출 없음: 해시·키·모델 접근 전 점검·비용 상한
  python -m rag_routing.cross_eval run --call-api --sha256 <설정 sha256>  # R0 로컬 + J0 26회 + G0 26회

- 평가셋: ``cross_expression_v1.json`` (sha256 LF 고정값과 다르면 중단). eval_status=include 26문항만. X14(hold) 제외.
- R0·J0·G0 설정은 Dev38 때 고정한 파일을 그대로 읽습니다(재작성·수정 없음):
  Jev J0 = r1_dev38_j0_j1_v1.json, G0·R0 = r1_dev38_baselines_v1.json. R0 규칙 소스 해시가 그때와 같아야 합니다.
- 지표·결과 유형·실패 처리(실패 = 오답)·McNemar는 evaluate / baselines와 같은 함수.
- 이 셋은 R0 초기 예측을 본 뒤 검수한 의도적 표면 교란 셋입니다. 독립 블라인드 평가가 아니며 Dev38과 합산하지 않습니다.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

from rag_routing import baselines as B
from rag_routing import evaluate as E
from rag_routing import openai_router as G
from rag_routing import route_one as R
from rag_routing import rule_router as RR
from rag_routing.dataset import ROOT, RouteItem, sha256_lf
from rag_routing.experiments import canonical, load_config as load_jev_config

CROSS_PATH = ROOT / "ai" / "rag_routing" / "labels" / "cross_expression_v1.json"
CROSS_SHA256_LF = "e7a9caceeb63d1cd27399f8285fe9f2d35b301065afd53607d4993e93f39e0d3"
BASELINES_SHA256_LF = "cf13d8acde2237a568a5bf9ab8433a2138b5376d805cc489453e0e33bc0af6c9"
CONFIG_PATH = ROOT / "ai" / "rag_routing" / "experiments" / "r1_cross_v1_r0_j0_g0_v1.json"
VERSION = "r1-cross-v1-r0-j0-g0-v1"
EXPECTED = {"DOCUMENT_SEARCH": 14, "EVIDENCE_ANSWER": 12}
JEV_CONTEXT_LIMIT = 64_000  # docs.typesafe.ai/models: 64k per request (default)


class CrossMismatch(ValueError):
    pass


def load_cross(path: Path = CROSS_PATH) -> tuple[list[RouteItem], dict]:
    if sha256_lf(path) != CROSS_SHA256_LF:
        raise CrossMismatch("cross_expression_v1.json sha256 differs from the frozen value")
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = [i for i in doc["items"] if i["eval_status"] == "include"]
    items = [RouteItem(i["query_id"], "cross_v1", i["form"], i["query"], i["route"], None, i.get("ambiguity_note"))
             for i in rows]
    counts = {lab: sum(i.route == lab for i in items) for lab in R.LABELS}
    if counts != EXPECTED or any(i["query_id"] == "X14" for i in rows):
        raise CrossMismatch(f"unexpected include set {counts}")
    return items, doc


def build_config() -> dict:
    jev = load_jev_config()
    base = B.load_config()
    if sha256_lf(B.CONFIG_PATH) != BASELINES_SHA256_LF:
        raise CrossMismatch("baselines config changed")
    if sha256_lf(Path(RR.__file__)) != base["r0"]["source_sha256_lf"]:
        raise CrossMismatch("R0 rule source changed since the Dev38 run")
    return {
        "marker": R.MARKER, "version": VERSION,
        "purpose": "교차 표현 v1 26문항 스트레스 테스트에서 R0·J0·G0 비교 (Dev38과 별도 보고, 합산 금지)",
        "data": {"file": "ai/rag_routing/labels/cross_expression_v1.json", "sha256_lf": CROSS_SHA256_LF,
                 "items": "eval_status=include 26 (DOCUMENT_SEARCH 14 / EVIDENCE_ANSWER 12)",
                 "excluded": ["X14 (hold: 문서에 평가 등급 없음, 근거 없음 테스트로 별도 관리)", "Holdout22"],
                 "nature": "R0 초기 예측을 본 뒤 검수한 의도적 표면 교란 스트레스 테스트. 독립 블라인드 평가 아님"},
        "arms": {
            "R0": {"source": "ai/rag_routing/rule_router.py", "version": RR.VERSION,
                   "source_sha256_lf": base["r0"]["source_sha256_lf"], "note": "Dev38 때와 같은 규칙 (해시 대조)"},
            "J0": {"config": "ai/rag_routing/experiments/r1_dev38_j0_j1_v1.json",
                   "config_sha256_lf": B.JEV_CONFIG_SHA256_LF, "experiment": "J0",
                   "prompt_sha256": jev["experiments"]["J0"]["prompt_sha256"],
                   "model_requested": jev["common"]["model_requested"], "timeout_s": jev["common"]["timeout_s"],
                   "retry": jev["common"]["retry"],
                   "note": "Dev38 J0와 같은 고정 설정. Dev38에서는 jev-1.14.0으로 해석됨. 응답 model로 변경 여부 확인"},
            "G0": {"config": "ai/rag_routing/experiments/r1_dev38_baselines_v1.json",
                   "config_sha256_lf": BASELINES_SHA256_LF, "model": base["g0"]["model"],
                   "system_prompt_sha256": base["g0"]["system_prompt_sha256"],
                   "temperature": base["g0"]["temperature"], "max_tokens": base["g0"]["max_tokens"],
                   "max_retries": base["g0"]["max_retries"], "timeout_s": base["g0"]["timeout_s"],
                   "price": base["g0"]["price"]},
        },
        "order": "문항 순서는 v1 파일 순서. 짝수 번째 문항은 J0→G0, 홀수 번째는 G0→J0 (시점 효과 상쇄). R0는 로컬에서 먼저 실행",
        "calls": {"J0": 26, "G0": 26, "total_api": 52},
        "latency_conditions": [
            "J0·G0를 같은 실행에서 번갈아 호출(같은 PC·네트워크·시간대). Dev38 실행과는 다른 시점",
            "제공자·엔드포인트가 다름(api.typesafe.ai vs api.openai.com)",
            "클라이언트 1개씩 재사용, 호출 1회 전후로만 측정. R0는 프로세스 안 정규식(비교 대상 아님)",
            "1회 측정, 반복 없음. 운영 응답 시간이 아님"],
        "metrics": "evaluate.summarize (strict: 실패 = 오답), baselines.paired (McNemar 정확검정 양측), R0 오답 문항의 J0·G0 예측 표",
    }


def write_config(out: Path = CONFIG_PATH) -> str:
    if out.exists():
        raise FileExistsError(f"{out} exists; a frozen config is never rewritten")
    out.write_text(json.dumps(build_config(), ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return sha256_lf(out)


def load_config(path: Path = CONFIG_PATH) -> dict:
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    if canonical(config) != canonical(build_config()):
        raise CrossMismatch("frozen cross config differs from the one built from current code/inputs")
    return config


def cost_upper(items, jev: dict, g0: dict) -> dict:
    """J0: 요청당 컨텍스트 한도(64k) × 단가 (Jev 토크나이저 미공개라 바이트 상한을 쓰지 않음).
    G0: BPE 토큰 ≤ UTF-8 바이트 상한 (baselines.max_cost_g0와 같은 방식)."""
    j0 = round(len(items) * JEV_CONTEXT_LIMIT * B.JEV_PRICE["input_per_btok"] / 1e9, 6)
    return {"J0_usd_upper": j0, "G0": B.max_cost_g0(items, g0)}


def run_api(items, jev: dict, g0: dict, jev_client, g0_client) -> tuple[list[dict], list[dict]]:
    j_recs, g_recs, n = [], [], 0
    for i, item in enumerate(items):
        order = ("J0", "G0") if i % 2 == 0 else ("G0", "J0")
        for arm in order:
            n += 1
            if arm == "J0":
                j_recs.append(E.classify(jev_client, jev, "J0", item, n))
            else:
                g_recs.append(G.classify(g0_client, g0, item, n))
    return j_recs, g_recs


def r0_failure_table(by_arm: dict[str, list[dict]], items) -> list[dict]:
    q = {i.query_id: i for i in items}
    idx = {arm: {r["query_id"]: r for r in recs} for arm, recs in by_arm.items()}
    rows = []
    for r in by_arm["R0"]:
        if r["outcome"] == "CORRECT":
            continue
        qid = r["query_id"]
        rows.append({"query_id": qid, "query": q[qid].query, "expected": r["expected"],
                     "R0": {"predicted": r["predicted"], "rule": r.get("rule"), "matched": r.get("matched")},
                     **{arm: {k: idx[arm][qid][k] for k in ("predicted", "outcome", "confidence")}
                        for arm in ("J0", "G0") if arm in idx}})
    return rows


def report(by_arm: dict[str, list[dict]], items) -> dict:
    out = B.build_comparison(by_arm)
    out["paired"] = {f"{a}_vs_{b}": B.paired(by_arm[a], by_arm[b]) for a, b in (("J0", "G0"), ("R0", "J0"), ("R0", "G0"))
                     if a in by_arm and b in by_arm}
    out["r0_failures"] = r0_failure_table(by_arm, items)
    return out


def check_access(jev_key: str, g0_key: str, jev: dict, g0: dict) -> dict:
    """과금 없는 메타데이터 조회만: Jev GET /v1/models, OpenAI GET /v1/models/{snapshot}."""
    from openai import OpenAI
    from typesafe_sdk import TypeSafeClient
    out = {}
    with TypeSafeClient(api_key=jev_key, base_url=jev["common"]["base_url"], timeout=30, retry=R.no_retry()) as c:
        out["jev_models"] = sorted(m.name for m in c.models.list().models)
    with OpenAI(api_key=g0_key, max_retries=0, timeout=30) as c:
        m = c.models.retrieve(g0["model"])
        out["g0_model"] = {"id": m.id, "shutdown_date": getattr(m, "shutdown_date", None)}
    return out


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Cross-expression v1 stress test: R0 / J0 / G0")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("freeze")
    for name in ("plan", "run"):
        s = sub.add_parser(name)
        s.add_argument("--env-file", type=Path, default=R.ENV_FILE)
        s.add_argument("--out", type=Path, default=R.OUT_DIR)
    sub.choices["plan"].add_argument("--check-access", action="store_true",
                                     help="과금 없는 모델 조회 2회로 접근 권한 확인")
    sub.choices["run"].add_argument("--call-api", action="store_true")
    sub.choices["run"].add_argument("--sha256")
    args = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    if args.cmd == "freeze":
        print(write_config())
        return 0
    try:
        config = load_config()
        items, _ = load_cross()
        jev, g0 = load_jev_config(), B.load_config()["g0"]
    except (CrossMismatch, ValueError, FileNotFoundError) as exc:
        print(f"STOP: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    config_sha = sha256_lf(CONFIG_PATH)
    jev_key, g0_key = R.load_api_key(args.env_file), G.load_api_key(args.env_file)
    head = {"marker": R.MARKER, "config_version": config["version"], "config_sha256_lf": config_sha,
            "data_sha256_lf": CROSS_SHA256_LF, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if args.cmd == "plan" or not args.call_api:
        info = {**head, "dry_run": True, "items": len(items), "counts": EXPECTED,
                "keys_present": {"TYPESAFE_API_KEY": jev_key is not None, "OPENAI_API_KEY": g0_key is not None},
                "cost_upper": cost_upper(items, jev, g0), "calls": config["calls"]}
        if args.cmd == "plan" and args.check_access and jev_key and g0_key:
            info["access"] = check_access(jev_key, g0_key, jev, g0)
        print(json.dumps(info, ensure_ascii=False, indent=1))
        return 0
    if args.sha256 != config_sha:
        print("STOP: --sha256 does not match the frozen cross config", file=sys.stderr)
        return 2
    if jev_key is None or g0_key is None:
        print("STOP: API key missing", file=sys.stderr)
        return 2
    from typesafe_sdk import TypeSafeClient
    t0 = time.perf_counter()
    r0 = B.run_r0(items)
    common = jev["common"]
    with TypeSafeClient(api_key=jev_key, model=common["model_requested"], base_url=common["base_url"],
                        timeout=common["timeout_s"], retry=R.no_retry()) as jc, G.make_client(g0_key, g0) as gc:
        j0, g0_recs = run_api(items, jev, g0, jc, gc)
    by_arm = {"R0": r0, "J0": j0, "G0": g0_recs}
    result = {**head, "wall_s": round(time.perf_counter() - t0, 1), "records": r0 + j0 + g0_recs,
              **report(by_arm, items)}
    out_dir = args.out / f"cross-v1-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    text = json.dumps(result, ensure_ascii=False, indent=1)
    for key in (jev_key, g0_key):
        if key in text:
            raise RuntimeError("API key leaked into the result; refusing to write it")
    E.write_result(out_dir, result, jev_key)
    print(json.dumps({a: {"accuracy": s["strict"]["accuracy"], "macro_f1": s["strict"]["macro_f1"],
                          "failures": s["failures"], "models": s["models"]} for a, s in result["summary"].items()},
                     ensure_ascii=False, indent=1))
    print(f"saved: {out_dir / 'results.json'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
