r"""Holdout22 최종 라우팅 평가 준비 + 운영 후보 설정(J0-ops, jev-1.14.0 고정). SIMULATION / NOT FOR REGULATORY USE.

  $env:PYTHONPATH='ai;backend'
  python -m rag_routing.holdout_eval freeze-ops        # 운영 후보 설정 초안 고정 (J0 프롬프트 그대로, 모델만 버전 고정)
  python -m rag_routing.holdout_eval freeze            # Holdout 평가 설정 고정 (G060 결정이 기록되기 전에는 run 불가)
  python -m rag_routing.holdout_eval plan              # 호출 없음. Holdout 원문을 출력하지 않음 (개수·해시만)
  python -m rag_routing.holdout_eval run --call-api --sha256 <설정 sha256>   # 승인 후 1회만

원칙
- Holdout 원문은 출력·저장하지 않습니다. 결과 파일에는 query_id·라벨·예측만 남기고, 쓰기 전에 원문이 섞였는지 검사합니다.
- 라우팅 정답은 문항별 검수 없이 **사전 등록 규칙**(출처 + query_type)으로만 붙입니다. 원문을 보고 라벨을 고치지 않습니다.
- 비교군 설정은 기존 고정 파일을 그대로 읽습니다(R0 규칙·J0 프롬프트·G0 프롬프트 수정 없음). J0-ops는 모델만 jev-1.14.0.
- Holdout은 한 번만 씁니다. 본 실행 직전에 Dev 문항 1개로 사전 호출(preflight)해 모델 고정·응답 형식을 확인하고,
  실패하면 Holdout을 호출하기 전에 멈춥니다.
"""

from __future__ import annotations

import argparse
import copy
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

from rag_routing import baselines as B
from rag_routing import evaluate as E
from rag_routing import openai_router as G
from rag_routing import route_one as R
from rag_routing.dataset import CONTENT_JSON, GOLD_XLSX, ROOT, RouteItem, sha256_bytes, sha256_lf
from rag_routing.experiments import canonical, load_config as load_jev_config

EXP_DIR = ROOT / "ai" / "rag_routing" / "experiments"
OPS_PATH = EXP_DIR / "ops_candidate_j0_jev-1.14.0_draft.json"
CONFIG_PATH = EXP_DIR / "r1_holdout22_v1.json"
PINNED_MODEL = "jev-1.14.0"
GOLD_SHA256 = "4e42ec53aebf060dcc949eac01e9fb1e622c51c74ba9abfb6d416cb68785d9e1"
CONTENT_SHA256_LF = "114e803822d0cf361000c500879537b10a082bfcc232994431dadaa4726cf342"
EXPECTED = {"gold_v2": 18, "content_v1": 4}
# 사전 등록 라벨 규칙 (원문을 보지 않고 정함). query_type 목록 밖이면 라벨을 붙이지 않고 멈춤.
ROUTE_RULE = {
    "gold_v2": {"route": "DOCUMENT_SEARCH",
                "query_types": ["date_scoped", "document_by_description", "document_by_id", "multi_document",
                                "result_document"],
                "basis": "Gold v2 48문항은 '감사관 문서 요청형'으로 재작성됨(워크북 변경이력 2026-11-09). Dev30은 같은 규칙으로 30/30 DS"},
    "content_v1": {"route": "EVIDENCE_ANSWER", "query_types": ["content_fact"],
                   "basis": "Content v1은 본문 사실을 묻는 질문(ADR-013). Dev8은 같은 규칙으로 8/8 EA"},
}
# G060 (Content v1 holdout, category '판단 원칙'): 승인·적격성 판단 질문 제외 결정과 충돌할 수 있어 사전 결정 필요.
G060_DECISION = None  # "include" | "exclude" — 팀 결정 후 코드에 기록하고 freeze. None이면 run 불가.


class HoldoutError(ValueError):
    pass


@dataclass(frozen=True)
class HoldoutItem:
    query_id: str
    source_dataset: str
    query_type: str
    category: str | None
    query: str  # 메모리에서만 사용. 출력·저장 금지
    route: str


# ---------------------------------------------------------------- operational candidate (draft)

def build_ops() -> dict:
    jev = load_jev_config()
    j0 = jev["experiments"]["J0"]
    return {
        "marker": R.MARKER, "version": "ops-candidate-j0-jev-1.14.0-draft",
        "status": "DRAFT — 운영 미연결. 팀 합의(ADR) 전 운영 코드에서 사용 금지",
        "derived_from": {"config": "ai/rag_routing/experiments/r1_dev38_j0_j1_v1.json",
                         "config_sha256_lf": B.JEV_CONFIG_SHA256_LF, "experiment": "J0"},
        "prompt": {"instructions": j0["instructions"], "criteria": jev["common"]["criteria"],
                   "prompt_sha256": j0["prompt_sha256"], "question_name": jev["common"]["question_name"]},
        "model": {"requested": PINNED_MODEL,
                  "reason": "실험에서 jev-latest가 모두 jev-1.14.0으로 해석됨(Dev38 38회·교차 26회). 별칭은 새 릴리스 때 이동하므로 고정",
                  "pinning_source": "https://docs.typesafe.ai/models — 버전 ID를 model 값으로 보내면 그 버전으로 처리 (2026-11-11 확인)",
                  "pinning_verified_by_call": False},
        "sdk": {"name": "typesafe-sdk", "version": jev["common"]["sdk_version"], "base_url": jev["common"]["base_url"]},
        "timeout_s": jev["common"]["timeout_s"], "retry": jev["common"]["retry"],
        "labels": jev["common"]["labels"],
        "fallback": {"on": ["TIMEOUT", "CONNECTION_ERROR", "API_ERROR", "PARSE_ERROR", "label outside labels"],
                     "route": "DOCUMENT_SEARCH",
                     "reason": "DOCUMENT_SEARCH는 기존 B0 Top5 그대로라 라우터 없이도 안전한 기본 동작. 실패를 답변 경로로 보내지 않음"},
        "confidence_threshold": None,
        "confidence_note": "임계값 미설정(결정 보류). confidence는 기록만 하고 경로 결정에 쓰지 않음",
        "scope_out": ["승인·적격성·공개 판단 질문은 라우터가 판단하지 않음 — 별도 안전 처리(TBD)",
                      "라우터 결과는 검색 결과·Rule Engine·Release Gate·QA 판단에 쓰지 않음 (contracts §0-6)"],
    }


def write_frozen(path: Path, data: dict) -> str:
    if path.exists():
        raise FileExistsError(f"{path} exists; a frozen config is never rewritten")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return sha256_lf(path)


def load_frozen(path: Path, builder) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if canonical(data) != canonical(builder()):
        raise HoldoutError(f"{path.name} differs from the one built from current code/inputs")
    return data


def ops_as_eval_config(ops: dict) -> dict:
    """evaluate.classify가 읽는 모양으로 변환 (instructions·criteria·question_name)."""
    return {"experiments": {"J0": {"instructions": ops["prompt"]["instructions"]}},
            "common": {"question_name": ops["prompt"]["question_name"], "criteria": ops["prompt"]["criteria"]}}


# ---------------------------------------------------------------- holdout loader (never prints text)

def load_holdout(gold_xlsx: Path = GOLD_XLSX, content_json: Path = CONTENT_JSON,
                 g060: str | None = G060_DECISION, *, hashes=(GOLD_SHA256, CONTENT_SHA256_LF),
                 expected: dict = EXPECTED) -> list[HoldoutItem]:
    """Holdout 행만 읽어 메모리로 돌려줍니다. 아무것도 출력하지 않습니다. 원본은 읽기만 합니다."""
    if sha256_bytes(Path(gold_xlsx).read_bytes()) != hashes[0]:
        raise HoldoutError("Gold v2 workbook sha256 changed")
    if sha256_lf(content_json) != hashes[1]:
        raise HoldoutError("Content v1 sha256 changed")
    from openpyxl import load_workbook
    items = []
    book = load_workbook(gold_xlsx, read_only=True, data_only=True)
    try:
        rows = iter(book["Gold Set"].values)
        header = next(rows)
        ix = {n: header.index(n) for n in ("query_id", "query", "query_type", "split")}
        for r in rows:
            if any(r) and r[ix["split"]] == "holdout":
                items.append(_item("gold_v2", r[ix["query_id"]], r[ix["query_type"]], None, r[ix["query"]]))
    finally:
        book.close()
    for q in json.loads(Path(content_json).read_text(encoding="utf-8"))["queries"]:
        if q.get("split") == "holdout":
            items.append(_item("content_v1", q["query_id"], q["query_type"], q.get("category"), q["query"]))
    counts = {s: sum(i.source_dataset == s for i in items) for s in expected}
    if counts != expected or len({i.query_id for i in items}) != len(items):
        raise HoldoutError(f"holdout counts {counts} != {expected} or duplicate ids")
    if g060 == "exclude":
        items = [i for i in items if i.query_id != "G060"]
    elif g060 not in ("include", None):
        raise HoldoutError("G060 decision must be include, exclude or None")
    return items


def _item(source, qid, qtype, category, query) -> HoldoutItem:
    rule = ROUTE_RULE[source]
    if qtype not in rule["query_types"]:
        raise HoldoutError(f"{qid}: query_type outside the pre-registered rule")  # 원문은 메시지에 넣지 않음
    if not isinstance(query, str) or not query.strip():
        raise HoldoutError(f"{qid}: empty query")
    return HoldoutItem(qid, source, qtype, category, query, rule["route"])


def as_route_items(items) -> list[RouteItem]:
    return [RouteItem(i.query_id, i.source_dataset, i.query_type, i.query, i.route, None, None) for i in items]


def text_digest(items) -> str:
    """원문을 남기지 않고 '어떤 원문으로 평가했는지'를 고정하는 해시."""
    return hashlib.sha256(canonical([[i.query_id, i.query] for i in items]).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- holdout evaluation config

def build_config() -> dict:
    base = B.load_config()
    return {
        "marker": R.MARKER, "version": "r1-holdout22-v1",
        "status": "준비됨, 미실행. G060 결정과 실행 승인 전에는 run 불가",
        "data": {"gold_v2": {"file": "backend/dummy_data/AuditFlow_AI_문서더미_109건.xlsx", "sha256": GOLD_SHA256,
                             "rows": "split=holdout 18"},
                 "content_v1": {"file": "backend/dummy_data/content_v1/content_v1.json",
                                "sha256_lf": CONTENT_SHA256_LF, "rows": "split=holdout 4"},
                 "label_rule": ROUTE_RULE,
                 "label_note": "문항별 사람 검수 없음(원문 비공개 유지). 결과를 보고 라벨·질문을 바꾸지 않음",
                 "g060": {"decision": G060_DECISION,
                          "reason": "category '판단 원칙' — 승인·적격성 판단 질문 제외 결정과 충돌 가능. 원문을 보지 않고 사전 결정"},
                 "exposure_note": "워크북 '변경이력' 시트에 Gold v2 holdout 원문이 있어 열람 이력이 있는 사람에게는 완전한 블라인드가 아님 "
                                  "(평가 작성 세션에서도 2026-11-11 초기 조사 중 출력에 노출된 적 있음)"},
        "arms": {
            "J0-ops": {"primary": True, "config": OPS_PATH.name, "model": PINNED_MODEL,
                       "prompt_sha256": build_ops()["prompt"]["prompt_sha256"]},
            "G0": {"config": "r1_dev38_baselines_v1.json", "config_sha256_lf": sha256_lf(B.CONFIG_PATH),
                   "model": base["g0"]["model"],
                   "system_prompt_sha256": base["g0"]["system_prompt_sha256"]},
            "R0": {"source_sha256_lf": base["r0"]["source_sha256_lf"], "local": True},
        },
        "preflight": "본 실행 직전 Dev38 G001 1건으로 J0-ops·G0 각 1회 호출. J0-ops 응답 model이 jev-1.14.0이 아니거나 "
                     "어느 쪽이든 실패하면 Holdout 호출 전에 중단",
        "order": "문항 순서는 로더 순서(Gold v2 → Content v1). 짝수 J0-ops→G0, 홀수 G0→J0-ops",
        "calls": {"preflight": 2, "J0-ops": "22 (G060 제외 시 21)", "G0": "22 (G060 제외 시 21)"},
        "outputs": "query_id·source·query_type·정답·예측·결과 유형·지연·토큰·비용만. 질문 원문·모델 원문 응답은 저장하지 않음",
        "metrics": "evaluate.summarize (strict) + baselines.paired (McNemar 정확검정). Dev38·교차 v1과 합산하지 않음",
    }


def leak_check(text: str, items) -> None:
    for i in items:
        if i.query in text:
            raise HoldoutError(f"{i.query_id}: holdout question text leaked into output")


def strip_text(records: list[dict]) -> list[dict]:
    out = []
    for r in records:
        r = copy.deepcopy(r)
        if r.get("error"):
            r["error"]["message"] = (r["error"].get("message") or "")[:120]
        out.append(r)
    return out


def preflight(jev_client, g0_client, ops_cfg: dict, g0: dict) -> dict:
    from rag_routing.dataset import load_dev38
    probe = next(i for i in load_dev38()[0] if i.query_id == "G001")
    j = E.classify(jev_client, ops_cfg, "J0", probe, 0)
    g = G.classify(g0_client, g0, probe, 0)
    ok = j["predicted"] is not None and j["model_response"] == PINNED_MODEL and g["predicted"] is not None
    return {"ok": ok, "jev_model_response": j["model_response"], "jev_outcome": j["outcome"],
            "g0_model_response": g["model_response"], "g0_outcome": g["outcome"]}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Holdout22 final routing evaluation (prepared, not run)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("freeze-ops")
    sub.add_parser("freeze")
    for name in ("plan", "run"):
        s = sub.add_parser(name)
        s.add_argument("--env-file", type=Path, default=R.ENV_FILE)
        s.add_argument("--out", type=Path, default=R.OUT_DIR)
    sub.choices["run"].add_argument("--call-api", action="store_true")
    sub.choices["run"].add_argument("--sha256")
    args = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    if args.cmd == "freeze-ops":
        print(write_frozen(OPS_PATH, build_ops()))
        return 0
    if args.cmd == "freeze":
        print(write_frozen(CONFIG_PATH, build_config()))
        return 0
    try:
        ops = load_frozen(OPS_PATH, build_ops)
        config = load_frozen(CONFIG_PATH, build_config)
    except (HoldoutError, FileNotFoundError) as exc:
        print(f"STOP: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    config_sha = sha256_lf(CONFIG_PATH)
    if args.cmd == "plan" or not args.call_api:
        try:
            items = load_holdout()
        except HoldoutError as exc:
            print(f"STOP: {exc}", file=sys.stderr)
            return 2
        info = {"marker": R.MARKER, "dry_run": True, "config_sha256_lf": config_sha, "ops_sha256_lf": sha256_lf(OPS_PATH),
                "items": len(items), "by_source": {s: sum(i.source_dataset == s for i in items) for s in EXPECTED},
                "routes": {lab: sum(i.route == lab for i in items) for lab in R.LABELS},
                "text_digest": text_digest(items), "g060_decision": G060_DECISION,
                "run_allowed": G060_DECISION is not None,
                "keys_present": {"TYPESAFE_API_KEY": R.load_api_key(args.env_file) is not None,
                                 "OPENAI_API_KEY": G.load_api_key(args.env_file) is not None}}
        text = json.dumps(info, ensure_ascii=False, indent=1)
        leak_check(text, items)
        print(text)
        return 0
    if G060_DECISION is None:
        print("STOP: G060 include/exclude decision is not recorded", file=sys.stderr)
        return 2
    if args.sha256 != config_sha:
        print("STOP: --sha256 does not match the frozen holdout config", file=sys.stderr)
        return 2
    jev_key, g0_key = R.load_api_key(args.env_file), G.load_api_key(args.env_file)
    if not (jev_key and g0_key):
        print("STOP: API key missing", file=sys.stderr)
        return 2
    from typesafe_sdk import TypeSafeClient
    from rag_routing.cross_eval import run_api
    g0 = B.load_config()["g0"]
    ops_cfg = ops_as_eval_config(ops)
    with TypeSafeClient(api_key=jev_key, model=PINNED_MODEL, base_url=ops["sdk"]["base_url"],
                        timeout=ops["timeout_s"], retry=R.no_retry()) as jc, G.make_client(g0_key, g0) as gc:
        pre = preflight(jc, gc, ops_cfg, g0)
        if not pre["ok"]:
            print(f"STOP: preflight failed {pre}", file=sys.stderr)
            return 2
        items = load_holdout()
        route_items = as_route_items(items)
        t0 = time.perf_counter()
        j0, g0r = run_api(route_items, ops_cfg, g0, jc, gc)
    for r in j0:
        r["experiment"] = "J0-ops"
    r0 = B.run_r0(route_items)
    for r in r0:
        r.pop("matched", None)  # 원문 조각 저장 금지
    by_arm = {"R0": strip_text(r0), "J0-ops": strip_text(j0), "G0": strip_text(g0r)}
    result = {"marker": R.MARKER, "config_sha256_lf": config_sha, "ops_sha256_lf": sha256_lf(OPS_PATH),
              "text_digest": text_digest(items), "preflight": pre, "wall_s": round(time.perf_counter() - t0, 1),
              "records": [r for recs in by_arm.values() for r in recs],
              "summary": {a: {k: v for k, v in E.summarize(recs, a).items()} for a, recs in by_arm.items()},
              "paired": {"J0-ops_vs_G0": B.paired(by_arm["J0-ops"], by_arm["G0"]),
                         "R0_vs_J0-ops": B.paired(by_arm["R0"], by_arm["J0-ops"])}}
    text = json.dumps(result, ensure_ascii=False, indent=1)
    leak_check(text, items)
    out_dir = args.out / f"holdout22-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    E.write_result(out_dir, result, jev_key)
    if g0_key in text:
        raise RuntimeError("API key leaked")
    print(f"saved: {out_dir / 'results.json'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
