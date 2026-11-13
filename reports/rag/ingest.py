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
HN_META = {  # 이름, 바뀐 점, 구분, 메모
    "X1-RULE": ("B2 + 규칙 필터 (미승인·구판 뒤로)", "미승인·효력 종료·구버전 문서를 순위 맨 뒤로", "B2 + 1개", ""),
    "X5-FAM-VER": ("B2 + 문서 계열 묶기 (같은 문서번호)", "같은 문서번호의 여러 판 중 1개만 상위에", "B2 + 1개", ""),
    "X5-FAM-ROOT": ("B2 + 문서 계열 묶기 (접미어 제거)", "같은 계열(예: STB-0107과 STB-0107-DATA) 중 1개만 상위에", "B2 + 1개", "사후 설계(Dev 분석 후)"),
    "X4-MMR-0.7": ("B2 + 중복 억제 MMR (λ 0.7)", "비슷한 문서가 연달아 오지 않게 다시 고름", "B2 + 1개", "사전 등록 값"),
    "X4-MMR-0.5": ("B2 + 중복 억제 MMR (λ 0.5)", "중복 억제를 더 강하게", "B2 + 1개", "민감도 확인용"),
    "X4-MMR-0.9": ("B2 + 중복 억제 MMR (λ 0.9)", "중복 억제를 더 약하게", "B2 + 1개", "민감도 확인용"),
    "X6-CEW-0.5": ("B2 정밀 재정렬 비중 ×0.5", "정밀 재정렬 점수의 반영 비율을 절반으로", "B2 설정 변경", "민감도 확인용"),
    "X6-CEW-1.5": ("B2 정밀 재정렬 비중 ×1.5", "반영 비율 1.5배", "B2 설정 변경", "민감도 확인용"),
    "X6-CEW-2.0": ("B2 정밀 재정렬 비중 ×2", "반영 비율 2배", "B2 설정 변경", "민감도 확인용"),
    "X6-CEW-3.0": ("B2 정밀 재정렬 비중 ×3", "반영 비율 3배", "B2 설정 변경", "민감도 확인용"),
    "X2-LISTWISE": ("B2 + LLM 목록 재정렬 (listwise)", "LLM이 후보 10개를 한 번에 보고 순서를 다시 매김", "B2 + 1개", "실행 대기: LLM API 키 필요"),
    "X3-PAIR-SET": ("B2 + LLM 쌍·묶음 비교 (pairwise·setwise)", "LLM이 문서를 2개씩 또는 몇 개씩 비교", "B2 + 1개", "실행 대기: LLM API 키 필요"),
    "X2-LIST-META": ("B2 + LLM 목록 재정렬 (메타데이터 포함)", "LLM이 후보 10개를 문서 속성과 함께 보고 순서를 다시 매김", "B2 + 1개", "LLM 실험"),
    "X2-LIST-PLAIN": ("B2 + LLM 목록 재정렬 (메타데이터 없이)", "같은 방식, 문서 속성 없이 — 속성 효과 비교용", "B2 + 1개", "LLM 실험 · 비교용"),
    "X3-SET4-META": ("B2 + LLM 묶음 비교 (setwise 4개씩)", "4개씩 묶어 가장 알맞은 문서를 고르는 토너먼트", "B2 + 1개", "LLM 실험"),
    "X3-PAIR-META": ("B2 + LLM 쌍 비교 (pairwise)", "2개씩 비교하는 토너먼트", "B2 + 1개", "LLM 실험"),
    "S1-SCOPE": ("B2 + 질문에서 범위 자동 추출 (Lot·변경번호·제품)", "질문 속 Lot·변경번호·제품과 다른 문서를 뒤로", "B2 + 1개", "Self-query 규칙"),
    "S2-DATE": ("B2 + 질문 날짜 기준 효력 필터", "질문에 적힌 날짜에 효력이 없는 문서를 뒤로", "B2 + 1개", "Self-query 규칙"),
    "S3-TYPE": ("B2 + 문서 종류 맞추기 (SOP·절차서)", "질문이 SOP·절차서를 찾으면 SOP가 아닌 문서를 뒤로", "B2 + 1개", "Self-query 규칙"),
    "S4-DOCNO": ("B2 + 질문 속 문서번호 맞추기", "질문 속 번호로 시작하지 않는 문서를 뒤로", "B2 + 1개", "Self-query 규칙"),
    "S5-ALL": ("B2 + Self-query 전부 (범위·날짜·종류·번호)", "S1~S4 모두 적용", "B2 + 4개 조합", "Self-query 규칙"),
    "S7-SCOPE-DATE": ("B2 + 범위·날짜 자동 필터 (S1+S2)", "질문 속 Lot·변경번호·제품과 날짜로 맞지 않는 문서를 뒤로", "B2 + 2개 조합", "Self-query v2 (v1 결과 본 뒤 재등록)"),
    "X8-S7-LIST-PLAIN": ("B2 + 범위·날짜 필터 → LLM 목록 재정렬", "S7로 맞지 않는 문서를 먼저 뒤로 보낸 뒤 LLM이 상위 10개를 다시 매김", "B2 + 2개 조합", "LLM 실험 · 조합"),
    "X9-S7-LIST-PLAIN-R5": ("B2 + 범위·날짜 필터 → LLM 목록 재정렬 (반복 5회 v2)", "X8과 같은 방법, 5회 새로 호출해 재판정", "B2 + 2개 조합", "LLM 실험 · v2 재판정"),
    "L2-LIST-PLAIN": ("B2 + 로컬 LLM 목록 재정렬 (qwen3.5:9b, 3회)", "X2-LIST-PLAIN과 같은 방법을 PC 안 로컬 모델로 — 문서 본문 외부 전송 없음", "B2 + 1개", "로컬 LLM 재검증"),
    "L9-S7-LIST-PLAIN": ("B2 + 범위·날짜 필터 → 로컬 LLM 목록 재정렬 (qwen3.5:9b, 3회)", "X9와 같은 방법을 PC 안 로컬 모델로 — 문서 본문 외부 전송 없음", "B2 + 2개 조합", "로컬 LLM 재검증"),
    "S6-LLM": ("B2 + LLM이 질문에서 조건 추출", "LLM이 조건을 뽑고 같은 규칙으로 적용", "B2 + 1개", "실행 대기: 로컬(API 키)"),
    "X7-INSTRUCT-RERANKER": ("지시문 따르는 재정렬기", "'구판·초안 제외' 같은 지시를 따르는 재정렬 모델로 교체", "모델 교체", "실행 대기: GPU 필요"),
}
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

    # ---- 신예림 HN 감소 실험 (B2 위 후처리, 결과 파일: results/hn-rerank-v1.json) ----
    hn_files = [p for p in (ROOT / "results" / "hn-rerank-v1.json", ROOT / "results" / "hn-llm-v1.json", ROOT / "results" / "selfquery-v1.json", ROOT / "results" / "selfquery-v2.json", ROOT / "results" / "hn-llm-s7-v1.json", ROOT / "results" / "hn-llm-s7-v2-rep1.json", ROOT / "results" / "hn-llm-local-qwen3.5-9b-rep1.json") if p.exists()]
    measured_prefixes = set()
    for hn_path in hn_files:
        hraw = hn_path.read_bytes()
        hr = json.loads(hraw)
        hsha = hashlib.sha256(hraw).hexdigest()
        if hr["source"]["sha256"] != shas["E16"]:
            problems.append("HN 실험 입력 E16 해시 불일치")
        reg = {x["id"]: x for x in experiments}
        for v, rid in (("B0", "RAG-B0"), ("B2", "RAG-B2")):
            if v not in hr["summary"]:
                continue
            for cell, m in hr["summary"][v].items():
                if m != reg[rid]["metrics"].get(cell):
                    problems.append(f"HN 실험 {v} {cell} 재계산 {m} != 등록값 {reg[rid]['metrics'].get(cell)}")
        checks.append("HN 실험: B0·B2 재계산 지표 == 등록값 (Dev30·Challenge13 × OFF/ON)" + ("" if not any(p.startswith("HN 실험") for p in problems) else " — 불일치"))
        hp = hr["per_query"]

        def hstats(cell, base, arm):
            rows = {q: {"on": {"A": hp[arm][cell][q], "Z": hp[base][cell][q]}} for q in hp[arm][cell]}
            return {k: pair_stats(rows, "on", "Z", "A", k) for k in METRICS}

        if "B0" not in hp:  # LLM 결과 파일에는 B0이 없음 → v1 결과 파일의 B0 문항별 값 사용 (같은 E16 입력)
            hp["B0"] = json.loads((ROOT / "results" / "hn-rerank-v1.json").read_text(encoding="utf-8"))["per_query"]["B0"]

        for v, desc in hr["prereg"]["variants"].items():
            meta = HN_META[v]
            if v not in hr["summary"]:  # 사전 등록했지만 아직 실행하지 않은 변형
                experiments.append({"id": f"HN-{v}", "name": meta[0], "tech": desc, "change": "B2 위에 " + meta[1], "kind": meta[2],
                                    "parent": "RAG-B2", "status": "미실행", "note": "실행 대기: 로컬에서 실행 가능(스크립트 준비됨)",
                                    "source": {"experiment": f"{hn_path.stem} 사전 등록", "file": "reports/rag/experiments/hn_llm_rerank.py", "ref": "experiment/rag-report-yerim"},
                                    "also_measured_in": [], "metrics": {}, "stats_vs_b0": {}})
                continue
            rec = {"id": f"HN-{v}", "name": meta[0], "tech": desc, "change": "B2(기본 + 정밀 재정렬) 위에 " + meta[1], "kind": meta[2],
                   "parent": "RAG-B2", "status": "측정 완료", "note": meta[3],
                   "source": {"experiment": f"{hn_path.stem} (신예림, E16 저장값 재정렬)", "arm": v, "file": f"reports/rag/results/{hn_path.name}", "sha256": hsha, "ref": "experiment/rag-report-yerim"},
                   "also_measured_in": [], "metrics": hr["summary"][v],
                   "stats_vs_b0": {c: hstats(c, "B0", v) for c in hr["summary"][v]},
                   "stats_vs_parent": {c: hstats(c, "B2", v) for c in hr["summary"][v]}}
            experiments.append(rec)
            measured_prefixes.add(v[:2])
        for v, why in hr["prereg"].get("not_run_here", {}).items():
            if any(h.exists() for h in hn_files if h.name == "hn-llm-v1.json") and v[:2] in ("X2", "X3"):
                continue  # LLM 결과가 들어오면 '실행 대기' 항목 대신 실제 결과를 씀
            meta = HN_META[v]
            experiments.append({"id": f"HN-{v}", "name": meta[0], "tech": why, "change": "B2 위에 " + meta[1], "kind": meta[2], "parent": "RAG-B2",
                                "status": "미실행", "note": meta[3], "source": {"experiment": "HN-rerank v1 사전 등록", "file": "reports/rag/experiments/hn_rerank.py", "ref": "experiment/rag-report-yerim"},
                                "also_measured_in": [], "metrics": {}, "stats_vs_b0": {}})

    # ---- LLM 반복 실행 판정 (사전 등록 기준: experiments/hn_llm_rerank.py ADOPTION) ----
    first = ROOT / "results" / "hn-llm-v1.json"
    rep_files = sorted((ROOT / "results").glob("hn-llm-v1-rep*.json"))
    if first.exists():
        runs = [json.loads(first.read_text(encoding="utf-8"))] + [json.loads(r.read_text(encoding="utf-8")) for r in rep_files]
        reg = {x["id"]: x for x in experiments}
        b0, b2 = reg["RAG-B0"]["metrics"], reg["RAG-B2"]["metrics"]
        cells = ["dev30/off", "dev30/on", "challenge13/off", "challenge13/on"]
        for r in runs[1:]:
            if r["summary"]["B2"] != runs[0]["summary"]["B2"]:
                problems.append("반복 실행 B2 기준값 불일치")
        for v in ("X2-LIST-META", "X2-LIST-PLAIN"):
            have = [r for r in runs if v in r["summary"]]
            if f"HN-{v}" not in reg or not have:
                continue
            per = {c: {m: [r["summary"][v][c][m] for r in have] for m in METRICS} for c in cells}
            n = len(have)
            hn_tot = [sum(r["summary"][v][c]["hn_all@5_total"] for c in cells) for r in have]
            b2_tot = sum(b2[c]["hn_all@5_total"] for c in cells)
            mean_tot = sum(hn_tot) / n
            crit = [
                ("C1-정답 지키기", all(x >= b0[c]["recall@5"] for c in cells for x in per[c]["recall@5"]),
                 " · ".join(f"{c} 최소 {min(per[c]['recall@5']):.3f} (B0 {b0[c]['recall@5']:.3f})" for c in cells)),
                ("C2-정답 순위", all(sum(per[c]["mrr@5"]) / n >= b0[c]["mrr@5"] for c in cells),
                 " · ".join(f"{c} 평균 {sum(per[c]['mrr@5']) / n:.3f} (B0 {b0[c]['mrr@5']:.3f})" for c in cells)),
                ("C3-함정 문서", mean_tot < b2_tot, f"평균 {mean_tot:.1f}건 vs B2 {b2_tot}건 (회차별 {hn_tot})"),
                ("C4-안정성", (max(hn_tot) - min(hn_tot)) < (b2_tot - mean_tot), f"회차 간 차이 {max(hn_tot) - min(hn_tot)}건 vs 감소폭 {b2_tot - mean_tot:.1f}건"),
            ]
            reg[f"HN-{v}"]["repeat"] = {"runs": n, "required": 3, "per_cell": per, "hn_total_by_run": hn_tot,
                                        "criteria": [{"name": a_, "pass": bool(b_), "detail": d_} for a_, b_, d_ in crit],
                                        "verdict": ("판정 대기 (반복 %d/3회)" % n) if n < 3 else ("채택 후보 확정" if all(c[1] for c in crit) else "채택 후보 탈락"),
                                        "files": [first.name] + [r.name for r in rep_files]}
            checks.append(f"LLM 반복 판정 {v}: {reg[f'HN-{v}']['repeat']['verdict']}")

    # ---- S7 → LLM 조합 반복 판정 (사전 등록: hn_llm_rerank.py ADOPTION_S7) ----
    s7_first = ROOT / "results" / "hn-llm-s7-v1.json"
    if s7_first.exists():
        reg = {x["id"]: x for x in experiments}
        s7_files = [s7_first] + sorted((ROOT / "results").glob("hn-llm-s7-v1-rep*.json"))
        runs = [json.loads(f.read_text(encoding="utf-8")) for f in s7_files]
        s7m = reg["HN-S7-SCOPE-DATE"]["metrics"]
        b0 = reg["RAG-B0"]["metrics"]
        cells = ["dev30/off", "dev30/on", "challenge13/off", "challenge13/on"]
        for r in runs:
            if any(r["summary"]["S7"][c] != s7m[c] for c in cells):
                problems.append("S7→LLM 결과 파일의 S7 기준값이 selfquery v2와 다름")
        v = "X8-S7-LIST-PLAIN"
        n = len(runs)
        per = {c: {m: [r["summary"][v][c][m] for r in runs] for m in METRICS} for c in cells}
        tot = [sum(r["summary"][v][c]["hn_all@5_total"] for c in cells) for r in runs]
        s7_tot = sum(s7m[c]["hn_all@5_total"] for c in cells)
        mean_tot = sum(tot) / n
        mrr_avg = sum(sum(per[c]["mrr@5"]) / n for c in cells) / 4
        s7_mrr = sum(s7m[c]["mrr@5"] for c in cells) / 4
        crit = [
            ("C1-정답 지키기", all(x >= b0[c]["recall@5"] for c in cells for x in per[c]["recall@5"]), " · ".join(f"{c} 최소 {min(per[c]['recall@5']):.3f}" for c in cells)),
            ("C2-정답 순위", all(sum(per[c]["mrr@5"]) / n >= b0[c]["mrr@5"] for c in cells), " · ".join(f"{c} 평균 {sum(per[c]['mrr@5']) / n:.3f} (B0 {b0[c]['mrr@5']:.3f})" for c in cells)),
            ("C3-함정 문서", mean_tot < s7_tot, f"평균 {mean_tot:.1f}건 vs S7 단독 {s7_tot}건 (회차별 {tot})"),
            ("C4-안정성", (max(tot) - min(tot)) < (s7_tot - mean_tot), f"회차 간 차이 {max(tot) - min(tot)}건 vs 감소폭 {s7_tot - mean_tot:.1f}건"),
            ("C5-조합 효과", mrr_avg > s7_mrr, f"4칸 평균 MRR {mrr_avg:.3f} vs S7 단독 {s7_mrr:.3f}"),
        ]
        if f"HN-{v}" in reg:
            reg[f"HN-{v}"]["repeat"] = {"runs": n, "required": 3, "per_cell": per, "hn_total_by_run": tot,
                                        "criteria": [{"name": a_, "pass": bool(b_), "detail": d_} for a_, b_, d_ in crit],
                                        "verdict": ("판정 대기 (반복 %d/3회)" % n) if n < 3 else ("채택 후보 확정" if all(c[1] for c in crit) else "채택 후보 탈락"),
                                        "files": [f.name for f in s7_files]}
            checks.append(f"LLM 반복 판정 {v}: {reg[f'HN-{v}']['repeat']['verdict']}")

    # ---- S7 → LLM 조합 v2 반복 5회 판정 (사전 등록: hn_llm_rerank.py ADOPTION_S7V2) ----
    v2_files = sorted((ROOT / "results").glob("hn-llm-s7-v2-rep*.json"))
    reg = {x["id"]: x for x in experiments}
    if v2_files and "HN-X9-S7-LIST-PLAIN-R5" in reg:
        import statistics
        runs = [json.loads(f.read_text(encoding="utf-8")) for f in v2_files]
        s7m, b0 = reg["HN-S7-SCOPE-DATE"]["metrics"], reg["RAG-B0"]["metrics"]
        cells = ["dev30/off", "dev30/on", "challenge13/off", "challenge13/on"]
        v = "X9-S7-LIST-PLAIN-R5"
        for r in runs:
            if any(r["summary"]["S7"][c] != s7m[c] for c in cells):
                problems.append("S7→LLM v2 결과 파일의 S7 기준값이 selfquery v2와 다름")
        n = len(runs)
        per = {c: {m: [r["summary"][v][c][m] for r in runs] for m in METRICS} for c in cells}
        tot = [sum(r["summary"][v][c]["hn_all@5_total"] for c in cells) for r in runs]
        s7_tot = sum(s7m[c]["hn_all@5_total"] for c in cells)
        mean_tot = sum(tot) / n
        sd = statistics.stdev(tot) if n > 1 else 0.0
        mrr_avg = sum(sum(per[c]["mrr@5"]) / n for c in cells) / 4
        s7_mrr = sum(s7m[c]["mrr@5"] for c in cells) / 4
        crit = [
            ("C1-정답 지키기", all(x >= b0[c]["recall@5"] for c in cells for x in per[c]["recall@5"]), " · ".join(f"{c} 최소 {min(per[c]['recall@5']):.3f}" for c in cells)),
            ("C2-정답 순위", all(sum(per[c]["mrr@5"]) / n >= b0[c]["mrr@5"] for c in cells), " · ".join(f"{c} 평균 {sum(per[c]['mrr@5']) / n:.3f} (B0 {b0[c]['mrr@5']:.3f})" for c in cells)),
            ("C3-함정 문서", mean_tot < s7_tot, f"평균 {mean_tot:.1f}건 vs S7 단독 {s7_tot}건 (회차별 {tot})"),
            ("C4-안정성", 2 * sd < (s7_tot - mean_tot), f"표준편차×2 = {2 * sd:.1f}건 vs 감소폭 {s7_tot - mean_tot:.1f}건"),
            ("C5-조합 효과", mrr_avg > s7_mrr, f"4칸 평균 MRR {mrr_avg:.3f} vs S7 단독 {s7_mrr:.3f}"),
        ]
        reg[f"HN-{v}"]["repeat"] = {"runs": n, "required": 5, "per_cell": per, "hn_total_by_run": tot,
                                    "criteria": [{"name": a_, "pass": bool(b_), "detail": d_} for a_, b_, d_ in crit],
                                    "verdict": ("판정 대기 (반복 %d/5회)" % n) if n < 5 else ("채택 후보 확정" if all(c[1] for c in crit) else "채택 후보 탈락"),
                                    "files": [f.name for f in v2_files]}
        checks.append(f"LLM 반복 판정 {v}: {reg[f'HN-{v}']['repeat']['verdict']}")

    # ---- 로컬 LLM 재검증 3회 판정 (사전 등록: hn_llm_rerank.py ADOPTION_LOCAL) ----
    lo_files = sorted((ROOT / "results").glob("hn-llm-local-qwen3.5-9b-rep*.json"))
    reg = {x["id"]: x for x in experiments}
    if lo_files and "HN-L2-LIST-PLAIN" in reg:
        import statistics
        runs = [json.loads(f.read_text(encoding="utf-8")) for f in lo_files]
        s7m, b2m, b0 = reg["HN-S7-SCOPE-DATE"]["metrics"], reg["RAG-B2"]["metrics"], reg["RAG-B0"]["metrics"]
        cells = ["dev30/off", "dev30/on", "challenge13/off", "challenge13/on"]
        for r in runs:
            if any(r["summary"]["S7"][c] != s7m[c] or r["summary"]["B2"][c] != b2m[c] for c in cells):
                problems.append("로컬 LLM 결과 파일의 B2·S7 기준값이 등록값과 다름")
            if r["run"].get("length_cut") or r["run"].get("format_failures"):
                problems.append(f"로컬 LLM 회차 {r['repeat_index']}: 잘림·형식 오류 있음")
        n = len(runs)
        same = all(r["per_query"] == runs[0]["per_query"] for r in runs)
        for v, ref_name, refm in (("L2-LIST-PLAIN", "B2", b2m), ("L9-S7-LIST-PLAIN", "S7 단독", s7m)):
            per = {c: {m: [r["summary"][v][c][m] for r in runs] for m in METRICS} for c in cells}
            tot = [sum(r["summary"][v][c]["hn_all@5_total"] for c in cells) for r in runs]
            ref_tot = sum(refm[c]["hn_all@5_total"] for c in cells)
            mean_tot = sum(tot) / n
            sd = statistics.stdev(tot) if n > 1 else 0.0
            mrr_avg = sum(sum(per[c]["mrr@5"]) / n for c in cells) / 4
            s7_mrr = sum(s7m[c]["mrr@5"] for c in cells) / 4
            crit = [
                ("C1-정답 지키기", all(x >= b0[c]["recall@5"] for c in cells for x in per[c]["recall@5"]), " · ".join(f"{c} 최소 {min(per[c]['recall@5']):.3f}" for c in cells)),
                ("C2-정답 순위", all(sum(per[c]["mrr@5"]) / n >= b0[c]["mrr@5"] for c in cells), " · ".join(f"{c} 평균 {sum(per[c]['mrr@5']) / n:.3f} (B0 {b0[c]['mrr@5']:.3f})" for c in cells)),
                ("C3-함정 문서", mean_tot < ref_tot, f"평균 {mean_tot:.1f}건 vs {ref_name} {ref_tot}건 (회차별 {tot})"),
                ("C4-안정성", 2 * sd < (ref_tot - mean_tot), f"표준편차×2 = {2 * sd:.1f}건 vs 감소폭 {ref_tot - mean_tot:.1f}건" + (" — 3회 결과가 문항별로 완전히 같음(온도 0·seed 고정)" if same else "")),
            ]
            if v.startswith("L9"):
                crit.append(("C5-조합 효과", mrr_avg > s7_mrr, f"4칸 평균 MRR {mrr_avg:.3f} vs S7 단독 {s7_mrr:.3f}"))
            reg[f"HN-{v}"]["repeat"] = {"runs": n, "required": 3, "per_cell": per, "hn_total_by_run": tot,
                                        "criteria": [{"name": a_, "pass": bool(b_), "detail": d_} for a_, b_, d_ in crit],
                                        "verdict": ("판정 대기 (반복 %d/3회)" % n) if n < 3 else ("채택 후보 확정" if all(c[1] for c in crit) else "채택 후보 탈락"),
                                        "files": [f.name for f in lo_files], "model": runs[0]["run"]["models"], "identical_runs": same}
            checks.append(f"로컬 LLM 반복 판정 {v}: {reg[f'HN-{v}']['repeat']['verdict']}")

    # ---- 최종 시험셋(final v1) 1차 판정 (prereg/final-v1-prereg.md, addendum A1~A7) ----
    fj = ROOT / "results" / "final-v1-judgment.json"
    final_v1 = None
    if fj.exists():
        jd = json.loads(fj.read_text(encoding="utf-8"))
        reg = {x["id"]: x for x in experiments}
        dev_cells = ["dev30/off", "dev30/on", "challenge13/off", "challenge13/on"]

        def dev_stat(xid):
            x = reg[xid]
            if x.get("repeat") and x["repeat"].get("per_cell"):
                pc = x["repeat"]["per_cell"]
                hn = sum(sum(pc[c]["hn_all@5_total"]) / len(pc[c]["hn_all@5_total"]) for c in dev_cells)
                mrr = sum(sum(pc[c]["mrr@5"]) / len(pc[c]["mrr@5"]) for c in dev_cells) / 4
                rec = min(min(pc[c]["recall@5"]) for c in dev_cells)
            else:
                m = x["metrics"]
                hn = sum(m[c]["hn_all@5_total"] for c in dev_cells)
                mrr = sum(m[c]["mrr@5"] for c in dev_cells) / 4
                rec = min(m[c]["recall@5"] for c in dev_cells)
            return {"hn_total": round(hn, 1), "hn_per_cell": round(hn / 86, 3), "mrr": round(mrr, 4), "min_recall": rec}

        def fin_stat(name):
            cells = jd["cells"]
            if name == "B0":
                b = jd["B0"]
                hn = sum(b[c]["hn_all@5_total"] for c in cells)
                return {"hn_total": hn, "hn_per_cell": round(hn / 100, 3), "mrr": round(sum(b[c]["mrr@5"] for c in cells) / 2, 4),
                        "min_recall": min(b[c]["recall@5"] for c in cells)}
            r = jd["results"][name]
            runs = r["summary_by_run"]
            hn = sum(r["hn_total_by_run"]) / len(runs)
            mrr = sum(s[c]["mrr@5"] for s in runs for c in cells) / (2 * len(runs))
            return {"hn_total": round(hn, 1), "hn_per_cell": round(hn / 100, 3), "mrr": round(mrr, 4),
                    "min_recall": min(s[c]["recall@5"] for s in runs for c in cells)}

        rows = []
        for name, xid, label in (("B0", "RAG-B0", "기본 검색 (운영 기준선)"), ("B2", "RAG-B2", "정밀 재정렬(CE)"),
                                 ("S7", "HN-S7-SCOPE-DATE", "범위·날짜 규칙 필터"), ("L2", "HN-L2-LIST-PLAIN", "로컬 LLM 재정렬")):
            rows.append({"code": name, "label": label, "dev": dev_stat(xid), "final": fin_stat(name),
                         "verdict": None if name == "B0" else jd["results"][name]["verdict"],
                         "criteria": None if name == "B0" else jd["results"][name]["criteria"]})
        final_v1 = {"file": "reports/rag/results/final-v1-judgment.json", "sha256": hashlib.sha256(fj.read_bytes()).hexdigest(),
                    "candidates_sha256": jd["candidates_sha256"], "sealed_gold_sha256": jd["sealed_gold_sha256"],
                    "n_questions": 50, "cells": jd["cells"], "rows": rows, "by_group": jd["by_group_reference"],
                    "l2_latency": jd["l2_latency_reference"], "problems": jd["problems"],
                    "reference_vs_B0": {k: v["reference_vs_B0"] for k, v in jd["results"].items()}}
        if jd["problems"]:
            problems.append("최종 판정 파일에 문제 기록이 있음")
        checks.append("최종 시험셋 1차 판정: " + ", ".join(f"{r['code']} {r['verdict']}" for r in rows if r["verdict"]))

        # 2차(운영 입력) 트랙 — 보고용 (addendum A4·A6·A10~A12)
        sj = ROOT / "results" / "final-v1-secondary-judgment.json"
        if sj.exists():
            sd = json.loads(sj.read_text(encoding="utf-8"))
            c = sd["cells"][0]
            def sec_row(name):
                if name == "B0":
                    b = sd["B0"][c]
                    return {"code": "B0", "recall": b["recall@5"], "mrr": b["mrr@5"], "hn": b["hn_all@5_total"], "verdict": None, "criteria": None}
                r = sd["results"][name]; runs = r["summary_by_run"]
                return {"code": name, "recall": min(x[c]["recall@5"] for x in runs), "mrr": round(sum(x[c]["mrr@5"] for x in runs) / len(runs), 4),
                        "hn": round(sum(r["hn_total_by_run"]) / len(runs), 1), "verdict": r["verdict"], "criteria": r["criteria"]}
            ok = sd["success_only_reference"]
            final_v1["secondary"] = {"file": "reports/rag/results/final-v1-secondary-judgment.json", "sha256": hashlib.sha256(sj.read_bytes()).hexdigest(),
                                     "inputs_sha256": sd["secondary_inputs_sha256"], "candidates_sha256": sd["candidates_sha256"],
                                     "rows": [sec_row(n) for n in ("B0", "B2", "S7", "L2")], "failed": ok["failed"], "n_success": ok["n"],
                                     "success_only": {a: {"recall": ok[a][0][c]["recall@5"], "mrr": ok[a][0][c]["mrr@5"], "hn": ok[a][0][c]["hn_all@5_total"]} for a in ("B0", "B2", "S7", "L2")},
                                     "l2_calls": [x.get("calls") for x in sd["l2_latency_reference"]], "problems": sd["problems"]}
            if sd["problems"]:
                problems.append("2차 판정 파일에 문제 기록이 있음")
            checks.append("최종 시험셋 2차(운영 입력, 보고용): " + ", ".join(f"{r['code']} {r['verdict']}" for r in final_v1["secondary"]["rows"] if r["verdict"]))

    # 담당자·작업 구분 (보고서에서 두 작업을 나눠 보여주기 위함)
    for x in experiments:
        if x["id"].startswith("HN-"):
            x["owner"], x["track"] = "신예림", "함정 문서 줄이기 (B2 기준)"
            x["code"] = x["id"][3:]  # 예: S1-SCOPE, X2-LIST-PLAIN — 실험 기록과 같은 코드
            if not x["name"].startswith("["):
                x["name"] = f"[{x['code']}] {x['name']}"
        elif x["id"] == "RAG-B0":
            x["owner"], x["track"] = "공통", "기준선"
        else:
            x["owner"], x["track"] = "최윤지", "검색 구성 비교 (B0 기준)"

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
        "not_measured": ["답변 정확도", "문맥 관련성", "운영(CPU) 응답 시간", "질문당 비용", "Content v1 Dev8", "HN 실험의 Holdout18 (사용 안 함)"],
        "latency_gpu_e18": lat,
        "latency_note": reps["E18"]["latency_note"],
        "experiments": experiments,
        "final_v1": final_v1,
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
