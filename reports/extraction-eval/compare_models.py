"""두 모델의 추출 결과를 같은 문항끼리 짝지어 비교하고, 문항 파일의 사전 등록 판정 규칙(decision_rule)을 적용합니다.

    python reports/extraction-eval/compare_models.py <모델A 결과.json> <모델B 결과.json> [--cases <문항 파일>]

- 두 결과는 같은 문항 파일(sha256 같음)·같은 프롬프트 버전이어야 합니다(다르면 멈춤 — 모델만 바꾼 비교만 허용).
- 주 지표: 문항별 다수결 통과(실행 회수의 절반 넘게 통과) 비율. 짝지은 비교는 McNemar 정확검정(불일치 문항만 사용, 양측).
- 보조 지표: 회차 단위 엄격·관대 정답률, 원문 보존(description이 요청문 그대로의 일부인지), 범위 값 보존
  (항목의 범위 칸 값이 description에도 적혀 있는지 — description은 검색어 입력으로 쓰임), 반복 안정성, 지연.
- 비용은 결과 파일에 토큰 수가 없어 계산하지 않습니다(미측정).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
from math import comb
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIELDS = ("evidence_type_codes", "product_code", "lot_code", "change_number")
SCOPE = FIELDS[1:]


def mcnemar_exact(b: int, c: int) -> float:
    """불일치 b(A만 통과)·c(B만 통과)로 양측 정확 p값."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p = sum(comb(n, i) for i in range(k + 1)) / 2**n
    return min(1.0, 2 * p)


def _strip_prefix(text: str) -> str:
    t = text.strip()
    return t.split("]", 1)[1].strip() if t.startswith("[") and "]" in t else t


def summarize(res: dict, cases: dict) -> dict:
    runs = res["runs"]
    by_case: dict[str, list[dict]] = {}
    for row in res["log"]:
        by_case.setdefault(row["id"], []).append(row)
    majority = {cid: sum(r["pass"] for r in rows) * 2 > runs for cid, rows in by_case.items()}
    stable = {cid: len({json.dumps([{f: i[f] for f in FIELDS} for i in r["items"]]) for r in rows}) == 1
              for cid, rows in by_case.items()}  # fmt: skip
    items = [(row["id"], i) for row in res["log"] for i in row["items"]]
    verbatim = sum(_norm(i["description"]) in _norm(_strip_prefix(cases[cid]["text"])) for cid, i in items)
    scoped = [(cid, i) for cid, i in items if any(i[f] for f in SCOPE)]
    scope_kept = sum(all(i[f].upper() in i["description"].upper() for f in SCOPE if i[f]) for _, i in scoped)
    secs = [row["seconds"] for row in res["log"] if not row["error"]]
    by_type: dict[str, list[bool]] = {}
    for cid, ok in majority.items():
        by_type.setdefault(cases[cid].get("type", "-"), []).append(ok)
    return {
        "model": res["model"], "runs": runs, "n": len(majority), "majority": majority,
        "majority_rate": sum(majority.values()) / len(majority),
        "run_strict": (res["total_pass"], res["total"]),
        "run_lenient": (res.get("total_pass_lenient", res["total_pass"]), res["total"]),
        "verbatim": (verbatim, len(items)), "scope_kept": (scope_kept, len(scoped)),
        "stable": (sum(stable.values()), len(stable)),
        "sec_mean": statistics.mean(secs) if secs else None, "sec_median": statistics.median(secs) if secs else None,
        "errors": sum(1 for row in res["log"] if row["error"]),
        "by_type": {t: (sum(v), len(v)) for t, v in sorted(by_type.items())},
    }


def _norm(s: str) -> str:
    return " ".join(s.split())


def pct(a: int, b: int) -> str:
    return f"{a}/{b} ({a / b * 100:.1f}%)" if b else "-"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--cases", default=str(HERE / "model_compare_v2.json"))
    args = ap.parse_args()

    raw = Path(args.cases).read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    book = json.loads(raw.decode("utf-8"))
    cases = {c["id"]: c for c in book["cases"]}
    ra, rb = (json.loads(Path(p).read_text(encoding="utf-8")) for p in (args.a, args.b))
    for r in (ra, rb):
        if r["cases_sha256"] != sha:
            raise SystemExit(f"문항 파일이 다름: {r['model']} 결과의 sha256 {r['cases_sha256'][:8]} ≠ {sha[:8]}")
    if ra["prompt_version"] != rb["prompt_version"]:
        raise SystemExit(f"프롬프트 버전이 다름 ({ra['prompt_version']} / {rb['prompt_version']}) — 모델만 바꾼 비교가 아님")
    if ra["runs"] != rb["runs"]:
        raise SystemExit("실행 회수가 다름")

    A, B = summarize(ra, cases), summarize(rb, cases)
    b_only = [c for c in cases if B["majority"][c] and not A["majority"][c]]
    a_only = [c for c in cases if A["majority"][c] and not B["majority"][c]]
    p = mcnemar_exact(len(a_only), len(b_only))
    diff = B["majority_rate"] - A["majority_rate"]

    print(f"문항 파일 {Path(args.cases).name} sha256={sha}")
    print(f"프롬프트 {ra['prompt_version']} · 문항 {A['n']} × {A['runs']}회 · A={A['model']} / B={B['model']}\n")
    rows = [
        ("주) 문항별 다수결 통과", lambda s: pct(sum(s["majority"].values()), s["n"])),
        ("회차 엄격 정답", lambda s: pct(*s["run_strict"])),
        ("회차 관대 정답(참고)", lambda s: pct(*s["run_lenient"])),
        ("원문 그대로 description", lambda s: pct(*s["verbatim"])),
        ("범위 값이 description에 남음", lambda s: pct(*s["scope_kept"])),
        ("반복 결과 모두 같음", lambda s: pct(*s["stable"])),
        ("호출 오류", lambda s: str(s["errors"])),
        ("지연 평균 / 중앙(초)", lambda s: f"{s['sec_mean']:.2f} / {s['sec_median']:.2f}" if s["sec_mean"] else "-"),
    ]
    w = max(len(r[0]) for r in rows) + 2
    print(f"{'':{w}}{A['model']:>22}{B['model']:>22}")
    for name, fn in rows:
        print(f"{name:{w}}{fn(A):>22}{fn(B):>22}")
    print("\n유형별 다수결 통과")
    for t in A["by_type"]:
        print(f"  {t} {book.get('types', {}).get(t, ''):<40} {pct(*A['by_type'][t]):>14} {pct(*B['by_type'][t]):>14}")
    print(f"\nB−A 다수결 통과 차이 {diff * 100:+.1f}%p · McNemar 불일치 A만 {len(a_only)} / B만 {len(b_only)} → p={p:.3f}")
    print(f"  A만 통과: {a_only}\n  B만 통과: {b_only}")

    # 사전 등록 판정 규칙 (B = 채택 후보)
    va, vb = (s["scope_kept"][0] / s["scope_kept"][1] if s["scope_kept"][1] else 0 for s in (A, B))
    if diff < -0.05:
        verdict = "A — B를 쓸 근거 없음 (주 지표가 5%p 넘게 낮음)"
    elif (diff > 0 and p < 0.05) or (vb - va) >= 0.10:
        why = "주 지표 유의하게 높음" if (diff > 0 and p < 0.05) else f"범위 값 보존 +{(vb - va) * 100:.1f}%p"
        verdict = f"B — B 채택 근거 있음 (비열등 + {why})"
    else:
        verdict = "C — 정확도로는 구분되지 않음 → 비용·지원 상태로 결정"
    print(f"\n사전 등록 판정: {verdict}")
    print("(규칙: 문항 파일 decision_rule. 비용은 미측정, 이 판정에 넣지 않음)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
