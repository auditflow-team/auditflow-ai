"""Action Item 추출 독립 평가 실행기 (SIMULATION / NOT FOR REGULATORY USE).

저장소 최상위 폴더에서 실행합니다 (이 파일은 reports/extraction-eval/ 안에 있어야 함).

    python reports/extraction-eval/run_eval.py --selftest          # 키 없이: 정답표·후처리 점검 (LLM 호출 없음)
    python reports/extraction-eval/run_eval.py --runs 3            # 실제 GPT 호출 (OPENAI_API_KEY 필요)
    python reports/extraction-eval/run_eval.py --cases reports/extraction-eval/dev38_cases_v1.json --model gpt-4o-mini --runs 2

- 운영과 같은 추출 함수(app.action_items.extraction.extract_action_items)와 같은 비교 기준
  (scripts.evaluate_extraction: 개수·증빙 유형 순서·범위 3칸)을 씁니다. 저장소 코드는 바꾸지 않습니다.
- --model: 같은 추출 코드에서 모델만 바꿉니다(없으면 LLM_MODEL 환경변수, 그것도 없으면 운영 기본값).
- 문항에 alt_expected(판단이 갈리는 문항의 허용 답)가 있으면 엄격(expected만)·관대(expected 또는 alt) 두 가지로 셉니다.
- 외부로 보내는 것: 시스템 프롬프트와 이 파일의 합성 요청문뿐 (contracts §0-3). 문서 본문은 보내지 않습니다.
- 결과 파일(--out)에는 실행 날짜·모델·프롬프트 버전·문항 파일 sha256과 매 회 추출 결과가 남습니다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.action_items.extraction import (  # noqa: E402
    PROMPT_VERSION, LlmActionItem, LlmExtraction, extract_action_items,
)
from scripts.evaluate_extraction import FIELDS, _same_when_split  # noqa: E402


class _IdealLLM:
    """--selftest: 정답을 그대로 돌려주는 가짜 LLM (후처리가 정답을 바꾸지 않는지 확인)."""

    model = "selftest-ideal"

    def __init__(self, case: dict):
        descs = case.get("llm_descriptions") or ["d"] * len(case["expected"])
        self._out = LlmExtraction(items=[LlmActionItem(title="t", description=d, **e)
                                         for d, e in zip(descs, case["expected"])])

    def parse(self, system, user, schema):
        return self._out


def _diag(got: list[dict], exp: list[dict]) -> str:
    if len(got) != len(exp):
        return f"개수 {len(got)} (기대 {len(exp)})"
    bad = []
    for i, (g, e) in enumerate(zip(got, exp), 1):
        if g["evidence_type_codes"] != e["evidence_type_codes"]:
            bad.append(f"{i}번 유형 {g['evidence_type_codes']} (기대 {e['evidence_type_codes']})")
        for f in FIELDS[1:]:
            if g[f] != e[f]:
                bad.append(f"{i}번 {f} {g[f]} (기대 {e[f]})")
    return "; ".join(bad)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default=str(HERE / "new_cases_v1.json"))
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--out", default=None, help="결과 JSON (기본: reports/extraction-eval/results/…)")
    ap.add_argument("--selftest", action="store_true", help="LLM 호출 없이 정답표와 후처리 점검")
    ap.add_argument("--model", default=None, help="모델 이름 (예: gpt-4o-mini, gpt-5.4-mini)")
    args = ap.parse_args()

    raw = Path(args.cases).read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    cases = json.loads(raw.decode("utf-8"))["cases"]
    runs = 1 if args.selftest else args.runs
    if args.selftest:
        llm_for = _IdealLLM
        model = _IdealLLM.model
    else:
        from app.action_items.openai_client import OpenAIStructuredLLM

        shared = OpenAIStructuredLLM(model=args.model)
        llm_for = lambda case: shared  # noqa: E731
        model = shared.model

    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    print(f"started={started} model={model} prompt={PROMPT_VERSION} cases={len(cases)} runs={runs}")
    print(f"cases_file={Path(args.cases).name} sha256={sha}")

    def _match(got, exp, case):
        return got == exp or _same_when_split(got, dict(case, expected=exp))

    log, per_case, per_case_lenient = [], {c["id"]: 0 for c in cases}, {c["id"]: 0 for c in cases}
    for r in range(1, runs + 1):
        for c in cases:
            t0 = time.perf_counter()
            try:
                res = extract_action_items(c["text"], llm_for(c))
                got = [{f: getattr(i, f) for f in FIELDS} for i in res.items]
                ok = _match(got, c["expected"], c)
                ok_alt = ok or any(_match(got, a, c) for a in c.get("alt_expected", []))
                err, items, corr = None, [
                    {"title": i.title, "description": i.description, **{f: getattr(i, f) for f in FIELDS}} for i in res.items
                ], res.corrections
            except Exception as e:  # 추출 실패도 '불일치'로 셈 (숨기지 않음)
                ok, ok_alt, got, err, items, corr = False, False, [], f"{type(e).__name__}: {e}", [], []
            sec = round(time.perf_counter() - t0, 2)
            per_case[c["id"]] += ok
            per_case_lenient[c["id"]] += ok_alt
            log.append({"run": r, "id": c["id"], "pass": ok, "pass_lenient": ok_alt, "seconds": sec, "error": err, "items": items, "corrections": corr})
            mark = "PASS" if ok else ("ALT " if ok_alt else "FAIL")
            why = "" if ok else ("  → " + (err or _diag(got, c["expected"])))
            print(f"[{r}] {mark} {c['id']} ({sec}s){why}")

    total = sum(per_case.values())
    print("\n문항별 (통과 회수 / 실행 회수)")
    for c in cases:
        amb = f" (관대 {per_case_lenient[c['id']]}/{runs}, 판단 갈림)" if c.get("ambiguous") else ""
        print(f"  {c['id']}: {per_case[c['id']]}/{runs}{amb}  — {c.get('focus', '')}")
    total_l = sum(per_case_lenient.values())
    print(f"\n합계(엄격): {total}/{len(cases) * runs} 일치 · 모든 회차 통과 문항 {sum(v == runs for v in per_case.values())}/{len(cases)}")
    if any(c.get("alt_expected") for c in cases):
        print(f"합계(관대, 판단 갈리는 {sum(1 for c in cases if c.get('alt_expected'))}문항 허용 답 포함): {total_l}/{len(cases) * runs}")

    out = Path(args.out) if args.out else HERE / "results" / (
        f"{'selftest' if args.selftest else 'run'}_{Path(args.cases).stem}_{model}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        "simulation": "SIMULATION / NOT FOR REGULATORY USE", "started_utc": started, "model": model,
        "prompt_version": PROMPT_VERSION, "cases_file": Path(args.cases).name, "cases_sha256": sha, "runs": runs,
        "per_case_pass": per_case, "total_pass": total, "per_case_pass_lenient": per_case_lenient, "total_pass_lenient": total_l,
        "total": len(cases) * runs, "log": log,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"결과 파일: {out}")
    return 0 if total == len(cases) * runs else 1


if __name__ == "__main__":
    raise SystemExit(main())
