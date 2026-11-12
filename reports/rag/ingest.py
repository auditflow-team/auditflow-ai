"""RAG 실험 기록 → 누적 실험 데이터(data/experiments.json) 생성·검증.

원칙
- 원본 결과 파일은 읽기만 한다(git 브랜치에서 `git show`로 읽음, 파일 SHA-256 기록).
- 같은 설정이 여러 실험에서 측정되면 한 번만 센다. 대표 출처 하나를 정하고, 나머지 출처의 값이 같은지 대조한다.
- 원본 파일이 없는 이전 실험은 E18 보고서(FINAL-REPORT.md §4.2) 인용값만 넣고 "원본 미보유"로 표시한다.
- 측정되지 않은 지표는 넣지 않는다(보고서에서 '미측정'으로 표시).
- 통계: B0 대비 문항별 부호 검정·부트스트랩 95% 구간. E18에 저장된 값이 있으면 그대로 쓰고, 없으면 같은 방식
  (ai/rag_gold_v2/fusion.py sign_test·bootstrap_ci: 동점 제외 정확 이항 양측, 10,000회 seed 0)으로 계산한다.
  계산 구현은 E18 저장값과 대조해 맞는지 확인한다.

사용: python reports/rag/ingest.py   (저장소 루트에서)
"""
from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BRANCH = "origin/experiment/rag-1110-repro-share"
BASE = "docs/experiments/rag-1110"
SOURCES = {
    "E15": f"{BASE}/e15-exp-c/exp-c-report.json",
    "E16": f"{BASE}/e16-exp-ce5/ce5-report.json",
    "E17": f"{BASE}/e17-exp-f01/f01-report.json",
    "E18": f"{BASE}/e18-final-holdout/final-report.json",
}
E0_REF = ("origin/main", "ai/rag_gold_v2/reference/e0-dev30.json")
METRICS = ["recall@5", "mrr@5", "ndcg@5", "hn_all@5_total"]
PER_Q = {"recall@5": "recall@5", "mrr@5": "mrr@5", "ndcg@5": "ndcg@5", "hn_all@5_total": "hn_all@5"}
SETS = {"dev30": "dev30", "challenge13": "challenge13", "holdout18": "holdout18"}


def git_show(ref: str, path: str) -> bytes:
    return subprocess.run(["git", "show", f"{ref}:{path}"], check=True, capture_output=True).stdout


def load(ref: str, path: str):
    raw = git_show(ref, path)
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


# ---- 통계 (fusion.py와 같은 정의) ----
def sign_test(better: int, worse: int) -> float:
    n = better + worse
    if n == 0:
        return 1.0
    k = min(better, worse)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def bootstrap_ci(deltas: list[float], n: int = 10000, seed: int = 0) -> list[float]:
    import numpy as np  # fusion.py와 같은 난수 생성기·백분위 방식
    d = np.asarray(deltas, dtype=float)
    rng = np.random.default_rng(seed)
    means = d[rng.integers(0, len(d), (n, len(d)))].mean(axis=1)
    return [round(float(np.percentile(means, 2.5)), 4), round(float(np.percentile(means, 97.5)), 4)]


def _arm(scope_row: dict, arm: str) -> dict:
    """E18: row['B2'] / E16: row['B']['cerrf'] (이름 'B.cerrf')."""
    if arm in scope_row:
        return scope_row[arm]
    top, mode = arm.split(".")
    return scope_row[top][mode]


def pair_stats(per_query: dict, scope: str, base: str, arm: str, metric: str) -> dict:
    hib = metric != "hn_all@5_total"
    key = PER_Q[metric]
    deltas, better, worse = [], 0, 0
    for q, v in per_query.items():
        d = _arm(v[scope], arm)[key] - _arm(v[scope], base)[key]
        deltas.append(d)
        if abs(d) > 1e-12:
            if (d > 0) == hib:
                better += 1
            else:
                worse += 1
    return {"better": better, "worse": worse, "sign_test_p": round(sign_test(better, worse), 4),
            "bootstrap95_delta": bootstrap_ci(deltas), "computed_here": True}


# ---- 실험 정의 (같은 설정은 하나로) ----
# arm 키: (출처, 원본 이름). 첫 번째가 대표 출처.
CONFIGS = [
    dict(id="RAG-B0", name="B0 기본 검색 (현재 운영 기준선)", baseline=True,
         tech="키워드 검색(BM25) + 의미 검색(BGE-M3) + 순위 합치기(RRF)",
         change="— (기준)", kind="기준선",
         arms=[("E18", "B0"), ("E16", "A.base"), ("E16", "B.base"), ("E17", "F0"), ("E15", "C0")]),
    dict(id="RAG-B1", name="B1 점수 합치기 방식 변경 (DBSF)",
         tech="BM25 + BGE-M3 + 점수 정규화 합치기(DBSF)", change="합치기 방식 1개 변경 (RRF → DBSF)", kind="단일 변경",
         arms=[("E18", "B1"), ("E16", "C.base"), ("E17", "R2")]),
    dict(id="RAG-B2", name="B2 기본 + 정밀 재정렬 (CE-RRF)",
         tech="B0 상위 10개를 정밀 비교 모델(Cross-Encoder)로 다시 매겨 순위 합치기", change="정밀 재정렬 1개 추가", kind="단일 변경",
         arms=[("E18", "B2"), ("E16", "B.cerrf")]),
    dict(id="RAG-B3", name="B3 DBSF + 정밀 재정렬",
         tech="DBSF로 고른 상위 10개를 Cross-Encoder로 재정렬(CE-RRF)", change="합치기 방식 변경 + 정밀 재정렬 (2개 조합)", kind="조합",
         arms=[("E18", "B3"), ("E16", "C.cerrf")]),
    dict(id="RAG-B4", name="B4 의미 검색 모델 교체(Qwen 0.6B) + DBSF",
         tech="BM25 + Qwen3-Embedding-0.6B + DBSF", change="의미 검색 모델 교체 + 합치기 방식 변경 (2개 조합)", kind="조합",
         note="결과를 본 뒤 찾은 조합(사후 발견)", arms=[("E18", "B4"), ("E16", "E.base"), ("E17", "F1")]),
    dict(id="RAG-Q-RRF", name="의미 검색 모델 교체(Qwen 0.6B)만",
         tech="BM25 + Qwen3-Embedding-0.6B + RRF", change="의미 검색 모델 1개 교체", kind="단일 변경",
         arms=[("E16", "D.base"), ("E17", "R1"), ("E15", "C1")]),
    dict(id="RAG-Q-RRF-FP16", name="Qwen 0.6B 반정밀도(fp16)",
         tech="BM25 + Qwen3-Embedding-0.6B(fp16) + RRF", change="의미 검색 모델 교체 + 계산 정밀도 낮춤", kind="조합",
         arms=[("E15", "C1h")]),
    dict(id="RAG-CE-ONLY", name="정밀 재정렬 단독 (CE 순위만)",
         tech="B0 상위 10개를 Cross-Encoder 점수 순서로만 정렬", change="정밀 재정렬 1개 추가 (순위 합치기 없이)", kind="단일 변경",
         arms=[("E16", "B.pure")]),
    dict(id="RAG-DBSF-CE-ONLY", name="DBSF + 재정렬 단독",
         tech="DBSF 상위 10개를 CE 점수 순서로만", change="합치기 방식 변경 + 재정렬 단독", kind="조합", arms=[("E16", "C.pure")]),
    dict(id="RAG-Q-RRF-CE", name="Qwen + RRF + 정밀 재정렬",
         tech="Qwen3-Embedding-0.6B + RRF → CE-RRF", change="모델 교체 + 재정렬", kind="조합", arms=[("E16", "D.cerrf")]),
    dict(id="RAG-Q-RRF-CE-ONLY", name="Qwen + RRF + 재정렬 단독",
         tech="Qwen3-Embedding-0.6B + RRF → CE 순위만", change="모델 교체 + 재정렬 단독", kind="조합", arms=[("E16", "D.pure")]),
    dict(id="RAG-Q-DBSF-CE", name="Qwen + DBSF + 정밀 재정렬",
         tech="Qwen3-Embedding-0.6B + DBSF → CE-RRF", change="모델 교체 + 합치기 변경 + 재정렬 (3개 조합)", kind="조합", arms=[("E16", "E.cerrf")]),
    dict(id="RAG-Q-DBSF-CE-ONLY", name="Qwen + DBSF + 재정렬 단독",
         tech="Qwen3-Embedding-0.6B + DBSF → CE 순위만", change="모델 교체 + 합치기 변경 + 재정렬 단독", kind="조합", arms=[("E16", "E.pure")]),
]
# 원본 결과 파일이 없어 E18 보고서 §4.2 인용값만 있는 실험 (Dev30 MRR@5만)
CITED = [
    dict(id="RAG-QWEN-RERANK-DEF", name="Qwen3-Reranker-0.6B 재정렬 (기본 지시문)", kind="단일 변경",
         tech="재정렬 모델을 Qwen3-Reranker-0.6B로", change="정밀 재정렬 모델 교체", mrr={"off": 0.7789, "on": 0.7772}, exp="E12 실험 A (A2)"),
    dict(id="RAG-QWEN-RERANK-DOM", name="Qwen3-Reranker-0.6B 재정렬 (도메인 지시문)", kind="단일 변경",
         tech="재정렬 모델 Qwen3-Reranker-0.6B + 도메인 지시문", change="정밀 재정렬 모델 교체", mrr={"off": 0.9167, "on": 0.9167}, exp="E12 실험 A (A3)"),
    dict(id="RAG-MINMAX", name="최솟값-최댓값 정규화 합치기 (min-max)", kind="단일 변경",
         tech="BM25 + BGE-M3 + min-max 정규화·실점수 보간", change="합치기 방식 변경", mrr={"off": 0.9833, "on": 0.9833}, exp="E13 실험 B (B2)"),
    dict(id="RAG-TMM", name="이론값 정규화 합치기 (TMM)", kind="단일 변경",
         tech="BM25 + BGE-M3 + TMM 정규화", change="합치기 방식 변경", mrr={"off": 0.9083, "on": 0.9083}, exp="E13 실험 B (B4)",
         note="E18 보고서: 유의한 악화"),
]
SET_IN = {"E15": {"dev30": "dev30", "challenge13": "challenge"}, "E16": {"dev30": "dev30", "challenge13": "challenge"},
          "E17": {"dev30": "dev30", "challenge13": "challenge"}, "E18": {"dev30": "dev30", "challenge13": "challenge13", "holdout18": "holdout18"}}


def metrics_of(rep, exp, set_key, scope, arm):
    s = rep["summary"].get(SET_IN[exp].get(set_key, "-"))
    if not s:
        return None
    m = s[scope]
    m = m["hybrid_doc"]["metrics"] if exp == "E15" else m["metrics"]
    return {k: m[arm][k] for k in METRICS} if arm in m else None


def per_query_of(rep, exp, set_key):
    if exp == "E15":
        return None
    return rep["per_query"].get(SET_IN[exp].get(set_key, "-"))


def main() -> int:
    reps, shas = {}, {}
    for e, p in SOURCES.items():
        reps[e], shas[e] = load(BRANCH, p)
    e0, e0_sha = load(*E0_REF)
    problems, checks = [], []

    # 기준선 E0 원본(main)과 E18 B0 대조
    for sc in ("off", "on"):
        for k in METRICS:
            a, b = e0["summary"][sc][k], reps["E18"]["summary"]["dev30"][sc]["metrics"]["B0"][k]
            checks.append(f"E0 reference vs E18 B0 dev30/{sc} {k}: {a} == {b}")
            if a != b:
                problems.append(checks[-1])

    # 통계 구현 검증: E18 저장값 vs 이번 계산
    pq = reps["E18"]["per_query"]["dev30"]
    for arm in ("B1", "B2", "B3", "B4"):
        for sc in ("off", "on"):
            for k in METRICS:
                mine = pair_stats(pq, sc, "B0", arm, k)
                st = reps["E18"]["summary"]["dev30"][sc]["pairs"][f"B0->{arm}"][PER_Q[k]]
                ok = abs(mine["sign_test_p"] - st["sign_test_p"]) < 1e-3 and \
                    all(abs(x - y) < 1e-3 for x, y in zip(mine["bootstrap95_delta"], st["bootstrap95_delta"]))
                if not ok:
                    problems.append(f"stat mismatch {arm} {sc} {k}: {mine} vs {st}")
    checks.append("통계 계산 구현 vs E18 저장값 (B1~B4 × OFF/ON × 4지표): " + ("일치" if not any(p.startswith("stat") for p in problems) else "불일치"))

    experiments = []
    for c in CONFIGS:
        rec = {k: v for k, v in c.items() if k != "arms"}
        src_exp, src_arm = c["arms"][0]
        rec["source"] = {"experiment": src_exp, "arm": src_arm, "file": SOURCES[src_exp], "sha256": shas[src_exp], "ref": BRANCH}
        rec["also_measured_in"] = [f"{e} {a}" for e, a in c["arms"][1:]]
        rec["status"] = "측정 완료"
        rec["metrics"], rec["stats_vs_b0"] = {}, {}
        for set_key in ("dev30", "challenge13", "holdout18"):
            for sc in ("off", "on"):
                m = metrics_of(reps[src_exp], src_exp, set_key, sc, src_arm)
                if m is None:
                    continue
                rec["metrics"][f"{set_key}/{sc}"] = m
                # 중복 출처 값 대조
                for e, a in c["arms"][1:]:
                    m2 = metrics_of(reps[e], e, set_key, sc, a)
                    if m2 is not None and m2 != m:
                        problems.append(f"{c['id']} {set_key}/{sc}: {src_exp} {src_arm} {m} != {e} {a} {m2}")
                # B0 대비 통계
                if c.get("baseline"):
                    continue
                if src_exp == "E18":
                    st = reps["E18"]["summary"][set_key][sc]["pairs"][f"B0->{src_arm}"]
                    rec["stats_vs_b0"][f"{set_key}/{sc}"] = {k: {"better": len(st[PER_Q[k]]["better"]), "worse": len(st[PER_Q[k]]["worse"]),
                                                                  "sign_test_p": st[PER_Q[k]]["sign_test_p"],
                                                                  "bootstrap95_delta": st[PER_Q[k]]["bootstrap95_delta"],
                                                                  "computed_here": False} for k in METRICS}
                else:
                    pqx = per_query_of(reps[src_exp], src_exp, set_key)
                    if pqx is not None:
                        rec["stats_vs_b0"][f"{set_key}/{sc}"] = {k: pair_stats(pqx, sc, "A.base", src_arm, k) for k in METRICS}
        experiments.append(rec)
    for c in CITED:
        rec = {k: v for k, v in c.items() if k not in ("mrr", "exp")}
        rec["status"] = "인용값만 (원본 파일 미보유)"
        rec["source"] = {"experiment": c["exp"], "file": f"{BASE}/e18-final-holdout/FINAL-REPORT.md §4.2", "ref": BRANCH}
        rec["also_measured_in"] = []
        rec["metrics"] = {f"dev30/{sc}": {"mrr@5": v} for sc, v in c["mrr"].items()}
        rec["stats_vs_b0"] = {}
        experiments.append(rec)

    # 지연시간 (GPU 실험값, 운영 응답시간 아님) — E18 stages
    lat = {}
    for st in reps["E18"]["stages"]:
        lat[st["stage"]] = {k: st[k] for k in st if k != "stage"}
    out = {
        "generated_from": {e: {"file": SOURCES[e], "sha256": shas[e], "ref": BRANCH} for e in SOURCES} | {"E0": {"file": E0_REF[1], "sha256": e0_sha, "ref": E0_REF[0]}},
        "baseline_id": "RAG-B0",
        "metrics_def": {
            "recall@5": "찾아야 할 정답 문서를 상위 5개 안에 얼마나 빠짐없이 가져왔나 (높을수록 좋음)",
            "mrr@5": "정답 문서가 얼마나 위쪽에 나왔나. 1위면 1.0, 2위면 0.5 (높을수록 좋음)",
            "ndcg@5": "정답들이 위쪽에 고르게 잘 배치됐나 (높을수록 좋음)",
            "hn_all@5_total": "상위 5개 안에 들어온 '함정 문서'(정답과 비슷하지만 틀린 문서) 수 합계 (낮을수록 좋음)",
        },
        "not_measured": ["답변 정확도", "문맥 관련성", "운영(CPU) 응답 시간", "질문당 비용", "Content v1 Dev8"],
        "latency_gpu_e18": lat,
        "latency_note": reps["E18"]["latency_note"],
        "experiments": experiments,
        "checks": checks,
        "problems": problems,
    }
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "data" / "experiments.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"experiments: {len(experiments)}  problems: {len(problems)}")
    for p in problems:
        print("  !", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
