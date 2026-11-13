"""최종 시험셋(final v1) 판정 — 사전 등록(reports/rag/prereg/final-v1-prereg.md §4)을 그대로 계산.

결과를 보기 전에 작성·커밋한 판정 코드입니다. 기준 숫자·후보·칸은 사전 등록과 같고, 이 파일에서 새로 정하지 않습니다.

입력
  --candidates : 최윤지 실행 결과 (E16 ce5-report.json 형식, per_query[<set-key>][qid] = {query, relevant, hard_negatives, off, on})
  --gold       : 봉인된 시험셋 xlsx (SHA-256이 addendum A1 값과 같아야 실행)
  --s7         : selfquery.py --v2 --input <candidates> --set final50=<set-key> 결과
  --l2         : hn_llm_rerank.py --local --only L2-LIST-PLAIN --input <candidates> --set final50=<set-key> 결과 3개 (회차 1·2·3)
출력
  --out (기본 reports/rag/results/final-v1-judgment.json)

판정 (2칸 = Scope OFF·ON, 비교 대상 = 같은 시험셋의 B0)
  C1 Recall@5 ≥ B0 (2칸 모두, L2는 3회 모두)   C2 MRR@5 ≥ B0 (2칸 모두, L2는 3회 평균)
  C3 HN@5 2칸 합계 < B0 (L2는 3회 평균)         C4 (L2만) 3회 합계 표준편차×2 < (B0 합계 − L2 평균 합계)
참고 보고(판정에 쓰지 않음): nDCG@5, B2 대비 차이, 문항별 개선·악화 수, 부호검정 p, Bootstrap 95% CI, 유형별 분리, L2 지연.

사용 (저장소 루트):
  python reports/rag/experiments/final_judge.py --candidates <파일> --gold <xlsx> --s7 <파일> --l2 <rep1> <rep2> <rep3>
  python reports/rag/experiments/final_judge.py --selftest   # 가짜 데이터로 흐름만 확인 (실제 결과 아님)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hn_rerank as base  # noqa: E402

SEALED_SHA256 = "be1ed7a699b61345be6d68d0be3a7b6ee2a38b71fdca868f94e5e17a583274c7"  # addendum A1
EXPECTED_IDS = [f"G{n:03d}" for n in range(61, 111)]
CELL = "final50"
SCOPES = ("off", "on")
CANDS = ("B2", "S7", "L2")
OUT_DEFAULT = base.REPO / "reports/rag/results/final-v1-judgment.json"
# 2차(운영 입력) 트랙 — addendum A4·A6·A10·A11. 판정 계산은 1차와 같고, 질문 대조 기준과 칸만 다름
SECONDARY_INPUTS_SHA256 = "314cdb9cb3436d6b2547036d19067a4ae5dc038b164046a042d85bd6eb177f3a"  # addendum A10
SECONDARY_SCOPES = ("extracted",)
OUT_SECONDARY = base.REPO / "reports/rag/results/final-v1-secondary-judgment.json"


def load_secondary_inputs(path: Path) -> dict:
    """A10 고정 입력 파일 → 문항별 request_text (성공) 또는 None (추출 실패)."""
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != SECONDARY_INPUTS_SHA256:
        raise SystemExit(f"GATE: 2차 입력 파일 해시 불일치 {sha} != A10 값 {SECONDARY_INPUTS_SHA256}")
    d = json.loads(raw)
    items = {}
    for ai in d["action_items"]:
        items.setdefault(ai["question_id"], []).append(ai)
    out = {}
    for q in d["questions"]:
        qid = q["question_id"]
        out[qid] = None if q["failure_reasons"] else items[qid][0]["request_text"]
    if sorted(out) != EXPECTED_IDS:
        raise SystemExit("GATE: 2차 입력 파일 문항이 G061–G110 50개가 아님")
    return out


# ---------- 통계 (ingest.py · fusion.py와 같은 방식) ----------
def sign_test(better: int, worse: int) -> float:
    n = better + worse
    if n == 0:
        return 1.0
    k = min(better, worse)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def bootstrap_ci(deltas: list[float], n: int = 10000, seed: int = 0) -> list[float]:
    import numpy as np
    d = np.asarray(deltas, dtype=float)
    rng = np.random.default_rng(seed)
    means = d[rng.integers(0, len(d), (n, len(d)))].mean(axis=1)
    return [round(float(np.percentile(means, 2.5)), 4), round(float(np.percentile(means, 97.5)), 4)]


def pair(base_q: dict, arm_q: dict, metric: str) -> dict:
    lower_better = metric == "hn_all@5"
    deltas = [arm_q[q][metric] - base_q[q][metric] for q in base_q]
    better = sum((d < 0) if lower_better else (d > 0) for d in deltas)
    worse = sum((d > 0) if lower_better else (d < 0) for d in deltas)
    return {"delta_mean": round(sum(deltas) / len(deltas), 4), "better": better, "worse": worse,
            "sign_test_p": round(sign_test(better, worse), 4), "bootstrap95_delta": bootstrap_ci(deltas)}


# ---------- 입력 확인 ----------
def load_gold(path: Path) -> dict:
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != SEALED_SHA256:
        raise SystemExit(f"GATE: 시험셋 해시 불일치 {sha} != 봉인값 {SEALED_SHA256}")
    from openpyxl import load_workbook
    rows = list(load_workbook(path, read_only=True, data_only=True)["Gold Set"].iter_rows(values_only=True))
    head = rows[0]
    gold = {}
    for r in rows[1:]:
        d = dict(zip(head, r))
        if d.get("split") != "final":
            continue
        split = lambda v: sorted(x.strip() for x in str(v or "").split("|") if x.strip())
        gold[d["query_id"]] = {"query": d["query"], "relevant": split(d["relevant_doc_ids"]), "hard_negatives": split(d["hard_negative_doc_ids"]),
                               "route_label": d.get("route_label"), "category": d.get("category"), "query_type": d.get("query_type")}
    if sorted(gold) != EXPECTED_IDS:
        raise SystemExit(f"GATE: 시험셋 문항이 G061–G110 50개가 아님 ({len(gold)}개)")
    return gold


def check_candidates(rep: dict, key: str, gold: dict, scopes: tuple = SCOPES, secondary: dict | None = None) -> list[str]:
    pq = rep["per_query"].get(key)
    if pq is None:
        raise SystemExit(f"GATE: 후보 파일에 per_query['{key}']가 없음 (있는 키: {list(rep['per_query'])})")
    if sorted(pq) != EXPECTED_IDS:
        raise SystemExit(f"GATE: 후보 파일 문항이 시험셋과 다름 ({len(pq)}개)")
    if rep.get("holdout_used"):
        raise SystemExit("GATE: 후보 파일에 holdout_used = true")
    problems = []
    for q, row in pq.items():
        g = gold[q]
        if secondary is None:
            if row["query"] != g["query"]:
                problems.append(f"{q} 질문 문장 다름")
        else:  # 2차: 질문 = 고정 입력의 request_text (실패 문항은 None), 원문 = 봉인 질문
            if row["query"] != secondary[q]:
                problems.append(f"{q} 질문이 2차 입력 파일의 request_text와 다름")
            if row.get("gold_query") != g["query"]:
                problems.append(f"{q} gold_query가 봉인 질문과 다름")
            if (secondary[q] is None) != all(row[sc] is None for sc in scopes):
                problems.append(f"{q} 추출 실패 여부가 2차 입력 파일과 다름")
        if sorted(row["relevant"]) != g["relevant"] or sorted(row["hard_negatives"]) != g["hard_negatives"]:
            problems.append(f"{q} 정답·함정 라벨이 봉인본과 다름")
        for sc in scopes:
            if row[sc] is None:
                continue
            b2, _ = base.cerrf(row[sc]["B"]["base"]["ranking"], base.ce_rows(row[sc]), 1.0)
            if b2 != row[sc]["B"]["cerrf"]["ranking"]:
                problems.append(f"{q}/{sc} B2 재계산 != 저장 B.cerrf")
    return problems


# ---------- 판정 ----------
def judge(rep: dict, key: str, gold: dict, s7: dict, l2s: list[dict], cand_sha: str, scopes: tuple = SCOPES, secondary: dict | None = None) -> dict:
    problems = check_candidates(rep, key, gold, scopes, secondary)
    pq = rep["per_query"][key]
    for name, f in [("S7", s7)] + [(f"L2 rep{x.get('repeat_index')}", x) for x in l2s]:
        if f["source"]["sha256"] != cand_sha:
            problems.append(f"{name} 결과의 입력 해시가 후보 파일과 다름")
    reps = sorted(x.get("repeat_index") for x in l2s)
    if reps != [1, 2, 3]:
        problems.append(f"L2 회차가 1·2·3이 아님: {reps}")
    for x in l2s:
        for k in ("length_cut", "format_failures"):
            if x["run"].get(k):
                problems.append(f"L2 rep{x.get('repeat_index')} {k} = {x['run'][k]} (사전 등록 §7: 오류 실행은 같은 설정으로 재실행 가능)")

    # 문항별 지표: B0·B2는 후보 파일에서 직접 계산, S7·L2는 각 결과 파일
    per = {"B0": {}, "B2": {}, "S7": {}, "L2": [{} for _ in l2s]}
    for sc in scopes:
        c = f"{CELL}/{sc}"
        per["B0"][c], per["B2"][c] = {}, {}
        for q, row in pq.items():
            rel, hn = set(row["relevant"]), set(row["hard_negatives"])
            if row[sc] is None:  # 2차 추출 실패: 검색 결과 없음 (A6·A10)
                per["B0"][c][q] = per["B2"][c][q] = base.metrics([], rel, hn)
                continue
            b0 = row[sc]["B"]["base"]["ranking"]
            b2, _ = base.cerrf(b0, base.ce_rows(row[sc]), 1.0)
            per["B0"][c][q] = base.metrics(b0, rel, hn)
            per["B2"][c][q] = base.metrics(b2, rel, hn)
        per["S7"][c] = {q: {k: v for k, v in s7["per_query"]["S7-SCOPE-DATE"][c][q].items() if k != "top5"} for q in pq}
        for i, x in enumerate(l2s):
            per["L2"][i][c] = {q: {k: v for k, v in x["per_query"]["L2-LIST-PLAIN"][c][q].items() if k != "top5"} for q in pq}
            if any(x["per_query"]["B2"][c][q]["mrr@5"] != per["B2"][c][q]["mrr@5"] or x["per_query"]["B2"][c][q]["hn_all@5"] != per["B2"][c][q]["hn_all@5"] for q in pq):
                problems.append(f"L2 rep{x.get('repeat_index')} 파일의 B2 값이 후보 파일 재계산과 다름 ({c})")
        if any(s7["per_query"]["B2"][c][q]["mrr@5"] != per["B2"][c][q]["mrr@5"] for q in pq):
            problems.append(f"S7 파일의 B2 값이 후보 파일 재계산과 다름 ({c})")

    cells = [f"{CELL}/{sc}" for sc in scopes]
    summ = lambda qs: base.summarize(qs)
    b0s = {c: summ(per["B0"][c]) for c in cells}
    b0_hn = sum(b0s[c]["hn_all@5_total"] for c in cells)
    results = {}
    for cand in CANDS:
        runs = per["L2"] if cand == "L2" else [per[cand]]
        sums = [{c: summ(r[c]) for c in cells} for r in runs]
        n = len(sums)
        hn_tot = [sum(s[c]["hn_all@5_total"] for c in cells) for s in sums]
        mean_hn = sum(hn_tot) / n
        mrr_mean = {c: sum(s[c]["mrr@5"] for s in sums) / n for c in cells}
        crit = [
            ("C1-정답 지키기", all(s[c]["recall@5"] >= b0s[c]["recall@5"] for s in sums for c in cells),
             " · ".join(f"{c} 최소 {min(s[c]['recall@5'] for s in sums):.4f} (B0 {b0s[c]['recall@5']:.4f})" for c in cells)),
            ("C2-정답 순위", all(mrr_mean[c] >= b0s[c]["mrr@5"] for c in cells),
             " · ".join(f"{c} {mrr_mean[c]:.4f} (B0 {b0s[c]['mrr@5']:.4f})" for c in cells)),
            ("C3-함정 문서", mean_hn < b0_hn, f"{len(cells)}칸 합계 {mean_hn:.1f} vs B0 {b0_hn} (회차별 {hn_tot})"),
        ]
        if cand == "L2":
            sd = statistics.stdev(hn_tot) if n > 1 else 0.0
            crit.append(("C4-안정성", 2 * sd < (b0_hn - mean_hn), f"표준편차×2 = {2 * sd:.2f} vs 감소폭 {b0_hn - mean_hn:.1f}"
                         + (" — 3회 문항별 결과 동일" if all(r == runs[0] for r in runs) else "")))
        # 참고: 문항별 비교 (L2는 문항별 3회 평균)
        avg_q = {c: {q: {m: sum(r[c][q][m] for r in runs) / n for m in ("recall@5", "mrr@5", "ndcg@5", "hn_all@5")} for q in pq} for c in cells}
        ref = {c: {m: pair(per["B0"][c], avg_q[c], m) for m in ("recall@5", "mrr@5", "ndcg@5", "hn_all@5")} for c in cells}
        ref_b2 = {c: {m: pair(per["B2"][c], avg_q[c], m) for m in ("mrr@5", "hn_all@5")} for c in cells} if cand != "B2" else None
        results[cand] = {"runs": n, "summary_by_run": sums, "hn_total_by_run": hn_tot,
                         "criteria": [{"name": a, "pass": bool(b), "detail": d} for a, b, d in crit],
                         "verdict": "통과" if all(x[1] for x in crit) else "미통과",
                         "reference_vs_B0": ref, "reference_vs_B2": ref_b2}

    # 참고: 유형별 분리 (판정에 쓰지 않음)
    groups = {"문서 요청형": lambda g: g["route_label"] == "DOCUMENT_SEARCH", "본문 사실형": lambda g: g["route_label"] == "EVIDENCE_ANSWER",
              "의도적 구판·미승인·다른 범위 요청": lambda g: str(g["category"] or "").startswith("의도적")}
    by_group = {}
    for gname, fn in groups.items():
        qs = [q for q in pq if fn(gold[q])]
        row = {"n": len(qs)}
        for arm in ("B0", "B2", "S7", "L2"):
            runs = per["L2"] if arm == "L2" else [per[arm]]
            row[arm] = {c: {"mrr@5": round(sum(r[c][q]["mrr@5"] for r in runs for q in qs) / (len(runs) * len(qs)), 4) if qs else None,
                            "hn_all@5_total": round(sum(r[c][q]["hn_all@5"] for r in runs for q in qs) / len(runs), 1)} for c in cells}
        by_group[gname] = row

    # 참고: 2차 — 추출 성공 문항만 (판정에 쓰지 않음, A6)
    ok_ref = None
    if secondary is not None:
        ok_q = [q for q in pq if secondary[q] is not None]
        ok_ref = {"n": len(ok_q), "failed": [q for q in pq if secondary[q] is None]}
        for arm in ("B0", "B2", "S7", "L2"):
            runs = per["L2"] if arm == "L2" else [per[arm]]
            ok_ref[arm] = [{c: summ({q: r[c][q] for q in ok_q}) for c in cells} for r in runs]
    lat = [{"repeat": x.get("repeat_index"), "p50_ms": x["run"].get("latency_ms_p50"), "p95_ms": x["run"].get("latency_ms_p95"),
            "calls": x["run"].get("calls"), "cache_hits": x["run"].get("cache_hits"), "models": x["run"].get("models")} for x in l2s]
    return {"prereg": "reports/rag/prereg/final-v1-prereg.md (+ addendum)", "sealed_gold_sha256": SEALED_SHA256,
            "candidates_sha256": cand_sha, "cells": cells, "B0": b0s, "B0_hn_total": b0_hn,
            "results": results, "by_group_reference": by_group, "l2_latency_reference": lat, "problems": problems,
            **({"track": "secondary", "secondary_inputs_sha256": SECONDARY_INPUTS_SHA256, "success_only_reference": ok_ref} if secondary is not None else {})}


def print_table(out: dict) -> None:
    print("B0", {c: (s["recall@5"], s["mrr@5"], s["hn_all@5_total"]) for c, s in out["B0"].items()}, "HN 합계", out["B0_hn_total"])
    for cand, r in out["results"].items():
        print(f"{cand}: {r['verdict']}  " + " | ".join(f"{c['name']} {'O' if c['pass'] else 'X'} ({c['detail']})" for c in r["criteria"]))
    print("problems:", out["problems"] or "없음")


# ---------- 자체 시험 (가짜 데이터, 실제 결과 아님) ----------
def selftest() -> int:
    import random
    rnd = random.Random(1)
    docs = [f"DOC-{i:03d}" for i in range(1, 40)]
    gold = {q: {"query": f"질문 {q}", "relevant": [docs[i % 39]], "hard_negatives": [docs[(i + 1) % 39]],
                "route_label": "DOCUMENT_SEARCH" if i % 2 else "EVIDENCE_ANSWER", "category": "의도적 구버전 요청" if i < 3 else "기타", "query_type": "x"}
            for i, q in enumerate(EXPECTED_IDS)}
    pq = {}
    for q, g in gold.items():
        row = {"query": g["query"], "relevant": g["relevant"], "hard_negatives": g["hard_negatives"]}
        for sc in SCOPES:
            b0 = rnd.sample(docs, 15)
            ce = [{"doc": d, "base_rank": i + 1, "bm25_rank": i + 1, "dense_rank": rnd.randint(1, 20), "ce_rank": rnd.sample(range(1, 11), 10)[i] if i < 10 else 10, "ce_score": 0.5}
                  for i, d in enumerate(b0[:10])]
            ranks = list(range(1, 11)); rnd.shuffle(ranks)
            for r_, k in zip(ce, ranks):
                r_["ce_rank"] = k
            b2, _ = base.cerrf(b0, sorted(ce, key=lambda r: r["base_rank"]), 1.0)
            row[sc] = {"B": {"base": {"ranking": b0}, "cerrf": {"ranking": b2}, "ce": ce}}
        pq[q] = row
    rep = {"per_query": {"final": pq}, "holdout_used": False}
    sha = "selftest"

    def fake_out(variant, shift):
        per = {variant: {}, "B2": {}}
        for sc in SCOPES:
            c = f"{CELL}/{sc}"
            per[variant][c], per["B2"][c] = {}, {}
            for q, row in pq.items():
                rel, hn = set(row["relevant"]), set(row["hard_negatives"])
                b2, _ = base.cerrf(row[sc]["B"]["base"]["ranking"], base.ce_rows(row[sc]), 1.0)
                rk = b2[shift:] + b2[:shift]
                per[variant][c][q] = {**base.metrics(rk, rel, hn), "top5": rk[:5]}
                per["B2"][c][q] = {**base.metrics(b2, rel, hn), "top5": b2[:5]}
        return per

    s7 = {"source": {"sha256": sha}, "per_query": fake_out("S7-SCOPE-DATE", 0)}
    l2s = [{"repeat_index": i, "source": {"sha256": sha}, "run": {"latency_ms_p50": 1, "latency_ms_p95": 2}, "per_query": fake_out("L2-LIST-PLAIN", 0)} for i in (1, 2, 3)]
    out = judge(rep, "final", gold, s7, l2s, sha)
    print_table(out)
    ok = not out["problems"]
    # 가짜 데이터에서 S7·L2 = B2 순위이므로 지표가 B2와 같고, 함정 문서가 줄지 않았으니 C3은 B2 결과와 같아야 함
    same = all(out["results"]["S7"]["summary_by_run"][0][c] == out["results"]["B2"]["summary_by_run"][0][c] for c in out["cells"])
    print("SELFTEST", "PASS" if ok and same else "FAIL")
    return 0 if ok and same else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidates", type=Path)
    ap.add_argument("--set-key", default="final", help="후보 파일 per_query 키 (기본 final)")
    ap.add_argument("--gold", type=Path)
    ap.add_argument("--s7", type=Path)
    ap.add_argument("--l2", type=Path, nargs="*")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--secondary-inputs", type=Path, help="2차 트랙: A10 고정 입력 파일 (주면 칸 = extracted, 질문 대조 = request_text)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not (a.candidates and a.gold and a.s7 and a.l2):
        ap.error("--candidates --gold --s7 --l2 모두 필요")
    raw = a.candidates.read_bytes()
    sec = load_secondary_inputs(a.secondary_inputs) if a.secondary_inputs else None
    out = judge(json.loads(raw), a.set_key, load_gold(a.gold), json.loads(a.s7.read_text(encoding="utf-8")),
                [json.loads(p.read_text(encoding="utf-8")) for p in a.l2], hashlib.sha256(raw).hexdigest(),
                SECONDARY_SCOPES if sec is not None else SCOPES, sec)
    a.out = a.out or (OUT_SECONDARY if sec is not None else OUT_DEFAULT)
    a.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print_table(out)
    return 1 if out["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
