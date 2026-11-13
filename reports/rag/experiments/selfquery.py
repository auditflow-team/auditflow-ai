"""Self-query 필터 실험 v1 — 질문 문장에서 조건(Lot·변경번호·제품·날짜·문서 종류·문서번호)을 뽑아,
조건과 맞지 않는 문서를 순위 뒤로 보냄(삭제 아님). 판단은 규칙, LLM 버전은 로컬 실행용으로 따로 등록.

입력: E16(ce5-report.json) 저장 순위(B0 = B.base, B2 = B.cerrf 재계산), 운영 메타데이터(xlsx 문서목록의
문서번호·문서유형·제품ID·Lot ID·변경번호·효력 시작/종료일). 정답·함정 라벨은 지표 계산에만 사용. Holdout 미사용.

참고: Scope ON은 Gold의 metadata_filters(사람이 붙인 Lot·변경번호)로 거른 결과 → '정답 범위를 알 때'의 상한.
Self-query는 같은 범위를 '질문 문장에서 자동으로' 뽑는 것이므로, 핵심 비교는 [Scope OFF + S1] vs [Scope ON].

사용 (저장소 루트): python3 reports/rag/experiments/selfquery.py → reports/rag/results/selfquery-v1.json
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hn_rerank as base  # noqa: E402

OUT = base.REPO / "reports/rag/results/selfquery-v1.json"
PASS_VALUES = {"공통", "해당 없음", "", "None"}  # 메타데이터 정의: 이 값이면 필터 통과
PLACEHOLDER_START = dt.datetime(2025, 1, 1)  # 메타데이터 정의: 카탈로그 자리값 → 날짜 비교에서 제외

PREREG = {
    "registered_at": "2026-11-12 (결과 확인 전). 주의: Dev30·Challenge13 질문 문장을 이미 본 상태에서 규칙을 정함",
    "action": "조건과 맞지 않는 문서를 순위 맨 뒤로(상대 순서 유지). 조건이 없으면 그대로",
    "variants": {
        "S1-SCOPE": "범위: 질문의 Lot(L-0000)·변경번호(CHG-0000)·제품(P-00)과 다른 문서를 뒤로. 문서 값이 '공통'·'해당 없음'이면 통과",
        "S2-DATE": "날짜: 질문에 'YYYY년 M월(D일)'이 있으면 그 시점에 효력이 없는 문서를 뒤로. 효력 시작일 2025-01-01(자리값)은 시작일 비교 제외",
        "S3-TYPE": "문서 종류: 질문에 'SOP' 또는 '절차서'가 있으면 SOP가 아닌 문서를 뒤로",
        "S4-DOCNO": "문서번호: 질문에 말뭉치 문서번호의 앞부분과 일치하는 번호(예: DEV-2507-03, VR-0412)가 있으면 그 번호로 시작하지 않는 문서를 뒤로",
        "S5-ALL": "S1~S4 모두 적용",
    },
    "bases": ["B2 (B0 + CE-RRF@10)", "B0"],
    "not_run_here": {
        "S6-LLM": "LLM(gpt-4o-mini)이 질문에서 같은 조건을 JSON으로 뽑고 같은 규칙으로 적용 — 로컬 실행 대기 (부정문 'A가 아니라' 처리 비교용)",
    },
    "known_limits": "부정 표현('DEV-2507-03 보고서가 아니라')을 규칙이 구분하지 못함(CH-09). 날짜가 '생산 시점' 등 다른 뜻일 수 있음",
}

PREREG_V2 = {
    "registered_at": "2026-11-12 (v2 결과 확인 전, v1 결과를 본 뒤 재등록)",
    "why": "v1에서 손해가 없던 두 규칙만 조합. 실패한 문서 종류(S3)·문서번호(S4)는 제외",
    "action": PREREG["action"],
    "variants": {"S7-SCOPE-DATE": "S1 범위(Lot·변경번호·제품) + S2 질문 날짜 효력 필터 — 둘 다 v1과 같은 규칙"},
    "bases": ["B2 (B0 + CE-RRF@10)", "B0"],
    "known_limits": "v1 결과를 보고 고른 조합이므로 개발용 셋 수치는 낙관적일 수 있음 → 새 시험셋 확인 필요",
}

LOT_RE = re.compile(r"(?<![A-Za-z0-9])L-\d{4}")
CHG_RE = re.compile(r"(?<![A-Za-z0-9])CHG-\d{4}")
PROD_RE = re.compile(r"(?<![A-Za-z0-9])P-\d{2}(?![0-9])")
DATE_RE = re.compile(r"(20\d\d)\s*년\s*(\d{1,2})\s*월(?:\s*(\d{1,2})\s*일)?")
SOP_RE = re.compile(r"SOP|절차서")
TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2,}(?:-[A-Z0-9]+)+")


def extract(q: str, docnos: list[str]) -> dict:
    out = {"lot": LOT_RE.findall(q), "chg": CHG_RE.findall(q), "prod": PROD_RE.findall(q), "date": None,
           "sop": bool(SOP_RE.search(q)), "docno": []}
    m = DATE_RE.search(q)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), m.group(3)
        if d:
            out["date"] = [dt.datetime(y, mo, int(d)).isoformat()[:10]] * 2
        else:
            nxt = dt.datetime(y + (mo == 12), mo % 12 + 1, 1)
            out["date"] = [dt.datetime(y, mo, 1).isoformat()[:10], (nxt - dt.timedelta(days=1)).isoformat()[:10]]
    for t in TOKEN_RE.findall(q):
        if t.startswith(("CHG-", "L-", "P-")):
            continue
        if any(no == t or no.startswith(t + "-") for no in docnos):
            out["docno"].append(t)
    return out


def mismatched(cond: dict, meta: dict, part: str) -> set[str]:
    bad = set()
    for d, m in meta.items():
        if part == "scope":
            for key, vals in (("Lot ID", cond["lot"]), ("변경번호", cond["chg"]), ("제품ID", cond["prod"])):
                v = str(m[key] or "").strip()
                if vals and v not in PASS_VALUES and v not in vals:
                    bad.add(d)
        elif part == "date" and cond["date"]:
            lo, hi = (dt.datetime.fromisoformat(x) for x in cond["date"])
            start, end = m["효력 시작일"], m["효력 종료일"]
            if isinstance(start, dt.datetime) and start != PLACEHOLDER_START and start > hi:
                bad.add(d)
            if isinstance(end, dt.datetime) and end < lo:
                bad.add(d)
        elif part == "type" and cond["sop"]:
            if m["문서유형"] != "SOP":
                bad.add(d)
        elif part == "docno" and cond["docno"]:
            no = str(m["문서번호"])
            if not any(no == t or no.startswith(t + "-") for t in cond["docno"]):
                bad.add(d)
    return bad


def _opt(name: str) -> list[str]:
    """--name 값 (여러 번 가능). 최종 시험셋 실행용 입력·출력 경로 옵션 (final-v1-prereg §6: 규칙 변경 없음)."""
    return [sys.argv[i + 1] for i, x in enumerate(sys.argv[:-1]) if x == name]


def main() -> int:
    v2 = "--v2" in sys.argv
    global OUT
    if v2:
        OUT = OUT.with_name("selfquery-v2.json")
    inp = _opt("--input")
    if _opt("--out"):
        OUT = Path(_opt("--out")[0]).resolve()
    raw = Path(inp[0]).read_bytes() if inp else base.git_show(base.E16)
    src_file = str(Path(inp[0]).resolve().relative_to(base.REPO)) if inp and Path(inp[0]).resolve().is_relative_to(base.REPO) else (inp[0] if inp else base.E16)
    rep = json.loads(raw)
    meta = base.load_meta()
    docnos = sorted({str(m["문서번호"]) for m in meta.values()})
    sets = dict(x.split("=", 1) for x in _opt("--set")) or {"dev30": "dev30", "challenge13": "challenge"}  # 셀 이름=per_query 키
    parts = {"S1-SCOPE": ["scope"], "S2-DATE": ["date"], "S3-TYPE": ["type"], "S4-DOCNO": ["docno"],
             "S5-ALL": ["scope", "date", "type", "docno"]}
    if v2:
        parts = {"S7-SCOPE-DATE": ["scope", "date"]}
    variants = ["B0", "B2"] + list(parts) + [f"B0+{v}" for v in parts]
    per = {v: {} for v in variants}
    conds = {}
    scopes = tuple(_opt("--scopes")[0].split(",")) if _opt("--scopes") else ("off", "on")  # 2차 트랙: --scopes extracted (addendum A11)
    for skey, src in sets.items():
        for sc in scopes:
            cell = f"{skey}/{sc}"
            for v in variants:
                per[v][cell] = {}
            for q, row in rep["per_query"][src].items():
                rel, hn = set(row["relevant"]), set(row["hard_negatives"])
                r = row[sc]
                if r is None:  # 2차 트랙 추출 실패 문항: 검색 결과 없음으로 셈 (addendum A6·A10 — 지표 0, HN 0)
                    for v in variants:
                        per[v][cell][q] = {**base.metrics([], rel, hn), "top5": []}
                    continue
                b0 = r["B"]["base"]["ranking"]
                b2, _ = base.cerrf(b0, base.ce_rows(r), 1.0)
                if b2 != r["B"]["cerrf"]["ranking"]:
                    print("GATE FAILED", cell, q)
                    return 1
                c = conds.setdefault(q, extract(row["query"], docnos))
                ranks = {"B0": b0, "B2": b2}
                for v, ps in parts.items():
                    bad = set().union(*(mismatched(c, meta, p) for p in ps))
                    ranks[v] = base.demote(b2, bad)
                    ranks[f"B0+{v}"] = base.demote(b0, bad)
                for v, rk in ranks.items():
                    per[v][cell][q] = {**base.metrics(rk, rel, hn), "top5": rk[:5]}
    out = {"prereg": PREREG_V2 if v2 else PREREG, "source": {"file": src_file, "ref": None if inp else base.BRANCH, "sha256": hashlib.sha256(raw).hexdigest()},
           "conditions": conds,
           "summary": {v: {c: base.summarize(qs) for c, qs in cells.items()} for v, cells in per.items()},
           "per_query": per}
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for v in variants:
        print(v.ljust(12), "  ".join(f"{c}: {s['mrr@5']:.4f}/{s['recall@5']:.4f}/{s['hn_all@5_total']}" for c, s in out["summary"][v].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
