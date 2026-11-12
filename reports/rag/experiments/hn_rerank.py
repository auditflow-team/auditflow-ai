"""HN(함정 문서) 감소 실험 — B2(B0 + Cross-Encoder CE-RRF@10) 위에 후처리 방안을 얹어 비교.

GPU·모델 재실행 없이 E16(ce5-report.json)에 저장된 값만 씁니다:
  - B.base 전체 문서 순위(= B0), CE 입력 Top10의 bm25_rank·dense_rank·ce_score·ce_rank
평가: Dev30 + Challenge13, Scope OFF/ON. **Holdout은 읽지 않음** (E16에는 holdout이 없음).
평가 라벨(정답·HN)은 지표 계산에만 쓰고, 방안의 입력으로 쓰지 않음. 방안 입력은 순위·CE 점수·운영 메타데이터
(문서번호·버전·승인상태·효력 종료일)·문서 본문 텍스트뿐.

사전 등록(PREREG): 결과를 보기 전에 정한 설정. 여러 값을 같이 보고하는 항목(CE 비중, MMR λ)은 '민감도'로만 보고하며
최고값을 골라 채택하지 않음.

사용 (저장소 루트): python3 reports/rag/experiments/hn_rerank.py
출력: reports/rag/results/hn-rerank-v1.json
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
OUT = REPO / "reports/rag/results/hn-rerank-v1.json"
BRANCH = "origin/experiment/rag-1110-repro-share"
E16 = "docs/experiments/rag-1110/e16-exp-ce5/ce5-report.json"
XLSX = REPO / "backend/dummy_data/AuditFlow_AI_문서더미_109건.xlsx"
PDF_DIR = REPO / "backend/dummy_data"
TEXT_CACHE = REPO / "reports/rag/results/.text_cache"  # Git 제외 권장
RRF_K, TOP_N = 60, 10
AUDIT_DATE = dt.datetime(2026, 11, 5)
UNAPPROVED = {"초안", "검토중", "미승인"}

PREREG = {
    "registered_at": "2026-11-12 (결과 확인 전)",
    "base": "B2 = E16 B.cerrf (CE-RRF@10). w=1 재계산이 저장 순위와 같아야 실행",
    "variants": {
        "X1-RULE": "규칙 필터: 미승인·감사일(2026-11-05) 기준 효력 종료·같은 문서번호의 더 높은 승인 버전 존재 → 순위 맨 뒤로(삭제 아님, 상대 순서 유지)",
        "X5-FAM-VER": "문서 계열 묶기(버전): 같은 문서번호 중 가장 높은 순위 1개만 남기고 나머지는 맨 뒤로",
        "X5-FAM-ROOT": "문서 계열 묶기(계열): 문서번호 끝의 영문 접미어(-DATA·-INV·-CAPA 등)를 뗀 계열 기준으로 같은 처리. ※ Dev 분석(G017)을 본 뒤 설계 — 사후 설계",
        "X4-MMR-0.7": "MMR 중복 억제 λ=0.7 (사전 등록 값): Top10 안에서 관련도(CE-RRF 점수 min-max) λ·rel − (1−λ)·max 유사도로 다시 고름. 유사도 = 문서 본문 글자 2-gram TF-IDF 코사인",
        "X4-MMR-0.5": "MMR λ=0.5 (민감도)",
        "X4-MMR-0.9": "MMR λ=0.9 (민감도)",
        "X6-CEW-0.5": "CE 비중 0.5배: 1/(60+BM25)+1/(60+Dense)+0.5/(60+CE) (민감도)",
        "X6-CEW-1.5": "CE 비중 1.5배 (민감도)",
        "X6-CEW-2.0": "CE 비중 2배 (민감도)",
        "X6-CEW-3.0": "CE 비중 3배 (민감도)",
    },
    "not_run_here": {
        "X2-LISTWISE": "LLM listwise 프롬프트 — LLM API 키 필요 (이 환경: api.openai.com 차단, api.anthropic.com 키 없음)",
        "X3-PAIR-SET": "LLM pairwise/setwise 프롬프트 — 위와 같음",
        "X7-INSTRUCT-RERANKER": "지시문 따르는 재정렬기(FollowIR·Promptriever 계열 7B) — GPU 필요",
    },
}


def git_show(path: str) -> bytes:
    return subprocess.run(["git", "-C", str(REPO), "show", f"{BRANCH}:{path}"], check=True, capture_output=True).stdout


# ---------- 지표 (rag_step1.metrics.score_query와 같은 정의) ----------
def metrics(ranked: list[str], rel: set[str], hn: set[str], k: int = 5) -> dict:
    top = ranked[:k]
    ranks = [i for i, d in enumerate(top, 1) if d in rel]
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(k, len(rel)) + 1))
    return {"recall@5": len(ranks) / len(rel), "mrr@5": 1 / ranks[0] if ranks else 0.0,
            "ndcg@5": sum(1 / math.log2(i + 1) for i in ranks) / ideal, "hn_all@5": len(set(top) & hn)}


def summarize(per_q: dict) -> dict:
    n = len(per_q)
    return {"recall@5": round(sum(v["recall@5"] for v in per_q.values()) / n, 4),
            "mrr@5": round(sum(v["mrr@5"] for v in per_q.values()) / n, 4),
            "ndcg@5": round(sum(v["ndcg@5"] for v in per_q.values()) / n, 4),
            "hn_all@5_total": sum(v["hn_all@5"] for v in per_q.values())}


# ---------- 메타데이터·텍스트 ----------
def load_meta() -> dict:
    from openpyxl import load_workbook
    rows = list(load_workbook(XLSX, read_only=True)["문서목록"].iter_rows(values_only=True))
    head = rows[5]
    return {r[0]: dict(zip(head, r)) for r in rows[6:] if r[0] and str(r[0]).startswith("DOC-")}


def vkey(v) -> tuple:
    try:
        return tuple(int(x) for x in str(v).lstrip("vV").split("."))
    except ValueError:
        return (0,)


def flagged(meta: dict) -> dict[str, list[str]]:
    out = {}
    for d, m in meta.items():
        f = []
        if str(m["승인상태"]).strip() in UNAPPROVED:
            f.append("미승인")
        end = m["효력 종료일"]
        if isinstance(end, dt.datetime) and end < AUDIT_DATE:
            f.append("효력 종료")
        if any(x != d and meta[x]["문서번호"] == m["문서번호"] and str(meta[x]["승인상태"]).strip() not in UNAPPROVED
               and vkey(meta[x]["버전"]) > vkey(m["버전"]) for x in meta):
            f.append("새 버전 있음")
        if f:
            out[d] = f
    return out


def family_root(no: str) -> str:
    parts = str(no).split("-")
    while len(parts) > 2 and parts[-1].isalpha():
        parts.pop()
    return "-".join(parts)


def doc_texts(ids) -> dict[str, str]:
    TEXT_CACHE.mkdir(parents=True, exist_ok=True)
    pdfs = {p.name.split("_")[0]: p for p in PDF_DIR.glob("DOC-*.pdf")}
    out = {}
    for d in ids:
        c = TEXT_CACHE / f"{d}.txt"
        if not c.exists():
            try:  # 리눅스: poppler pdftotext (v1 결과 생성에 사용)
                txt = subprocess.run(["pdftotext", "-layout", str(pdfs[d]), "-"], check=True, capture_output=True).stdout.decode("utf-8", "ignore")
            except FileNotFoundError:  # Windows 등 pdftotext 없음: PyMuPDF (MMR 유사도 값이 조금 달라질 수 있음)
                import fitz
                with fitz.open(pdfs[d]) as pdf:
                    txt = "".join(page.get_text() for page in pdf)
            c.write_text(txt, encoding="utf-8")
        out[d] = re.sub(r"\s+", "", c.read_text(encoding="utf-8"))
    return out


def tfidf_vectors(texts: dict[str, str]) -> dict[str, dict]:
    grams = {d: Counter(t[i:i + 2] for i in range(len(t) - 1)) for d, t in texts.items()}
    df = Counter(g for c in grams.values() for g in c)
    n = len(grams)
    vecs = {}
    for d, c in grams.items():
        v = {g: (1 + math.log(tf)) * math.log((1 + n) / (1 + df[g])) for g, tf in c.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs[d] = {g: x / norm for g, x in v.items()}
    return vecs


def cos(a: dict, b: dict) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b.get(g, 0.0) for g, x in a.items())


# ---------- 순위 재계산 ----------
def ce_rows(qrow: dict) -> list[dict]:
    return sorted(qrow["B"]["ce"], key=lambda r: r["base_rank"])


def cerrf(base: list[str], rows: list[dict], w: float = 1.0) -> tuple[list[str], dict]:
    """cerrf.cerrf_order와 같은 정렬 키. w = CE 항의 비중."""
    key, score = {}, {}
    for r in rows:
        rrf = sum(1 / (RRF_K + x) for x in (r["bm25_rank"], r["dense_rank"]) if x)
        s = rrf + w / (RRF_K + r["ce_rank"])
        best = min(v for v in (r["bm25_rank"], r["dense_rank"], r["ce_rank"]) if v)
        key[r["doc"]] = (-s, best, r["base_rank"])
        score[r["doc"]] = s
    top = sorted(key, key=lambda d: key[d])
    return top + [d for d in base if d not in key], score


def demote(ranked: list[str], bad: set[str]) -> list[str]:
    return [d for d in ranked if d not in bad] + [d for d in ranked if d in bad]


def collapse(ranked: list[str], fam: dict[str, str]) -> list[str]:
    seen, keep, rest = set(), [], []
    for d in ranked:
        (rest if fam.get(d, d) in seen else keep).append(d)
        seen.add(fam.get(d, d))
    return keep + rest


def mmr(ranked: list[str], score: dict, vecs: dict, lam: float) -> list[str]:
    top = ranked[:TOP_N]
    s = [score[d] for d in top]
    lo, hi = min(s), max(s)
    rel = {d: (score[d] - lo) / (hi - lo) if hi > lo else 1.0 for d in top}
    chosen, pool = [], list(top)
    while pool:
        best = max(pool, key=lambda d: (lam * rel[d] - (1 - lam) * max((cos(vecs[d], vecs[c]) for c in chosen), default=0.0), -top.index(d)))
        chosen.append(best)
        pool.remove(best)
    return chosen + ranked[TOP_N:]


def main() -> int:
    raw = git_show(E16)
    rep = json.loads(raw)
    meta = load_meta()
    flags = flagged(meta)
    fam_ver = {d: m["문서번호"] for d, m in meta.items()}
    fam_root = {d: family_root(m["문서번호"]) for d, m in meta.items()}
    vecs = tfidf_vectors(doc_texts(meta.keys()))
    sets = {"dev30": "dev30", "challenge13": "challenge"}
    variants = ["B0", "B2"] + list(PREREG["variants"])
    per = {v: {} for v in variants}
    gate_mismatch = []
    for skey, src in sets.items():
        for sc in ("off", "on"):
            cell = f"{skey}/{sc}"
            for v in variants:
                per[v][cell] = {}
            for q, row in rep["per_query"][src].items():
                rel, hn = set(row["relevant"]), set(row["hard_negatives"])
                r = row[sc]
                base = r["B"]["base"]["ranking"]
                rows = ce_rows(r)
                b2, score = cerrf(base, rows, 1.0)
                if b2 != r["B"]["cerrf"]["ranking"]:
                    gate_mismatch.append(f"{cell} {q}")
                ranks = {"B0": base, "B2": b2,
                         "X1-RULE": demote(b2, set(flags)),
                         "X5-FAM-VER": collapse(b2, fam_ver),
                         "X5-FAM-ROOT": collapse(b2, fam_root)}
                for lam in (0.7, 0.5, 0.9):
                    ranks[f"X4-MMR-{lam}"] = mmr(b2, score, vecs, lam)
                for w in (0.5, 1.5, 2.0, 3.0):
                    ranks[f"X6-CEW-{w}"] = cerrf(base, rows, w)[0]
                for v, rk in ranks.items():
                    per[v][cell][q] = {**metrics(rk, rel, hn), "top5": rk[:5]}
    if gate_mismatch:
        print("GATE FAILED: B2 재계산 ≠ 저장 순위:", gate_mismatch[:10])
        return 1
    # 저장 지표와 재계산 지표 대조 (B0·B2)
    for v, arm in (("B0", "base"), ("B2", "cerrf")):
        for skey, src in sets.items():
            for sc in ("off", "on"):
                stored = rep["summary"][src][sc]["metrics"][f"B.{arm}"] if f"B.{arm}" in rep["summary"][src][sc]["metrics"] else None
                mine = summarize(per[v][f"{skey}/{sc}"])
                if stored and any(abs(stored[k] - mine[k]) > 1e-4 for k in mine):
                    print("METRIC MISMATCH", v, skey, sc, stored, mine)
                    return 1
    out = {"prereg": PREREG, "source": {"file": E16, "ref": BRANCH, "sha256": hashlib.sha256(raw).hexdigest()},
           "flags": flags, "gates": {"b2_recomputed_equals_stored": True, "b0_b2_metrics_equal_stored": True},
           "summary": {v: {c: summarize(qs) for c, qs in cells.items()} for v, cells in per.items()},
           "per_query": per}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for v in variants:
        print(v.ljust(13), "  ".join(f"{c}: {s['mrr@5']:.4f}/{s['recall@5']:.4f}/{s['hn_all@5_total']}" for c, s in out["summary"][v].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
