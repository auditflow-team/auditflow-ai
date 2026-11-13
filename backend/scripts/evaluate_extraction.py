"""Action Item 추출 평가 — 실제 LLM(기본 GPT-5.4-mini, LLM_MODEL로 변경)을 호출해 시나리오 케이스와 비교합니다.

    cd backend && python -m scripts.evaluate_extraction

- 필요: OPENAI_API_KEY (루트 .env), `pip install -r requirements.txt`
- 케이스: tests/backend/action_items/extraction_cases.json (= docs/e2e-demo-scenario.md §4)
- 비교: Action Item 개수, 증빙 유형(순서대로), 범위 3칸. 제목·설명 문구는 비교하지 않습니다.
- CI에서는 실행하지 않습니다 (실제 API 호출, docs/ci-design.md). 결과 수치를 문서에 쓸 때는
  실행 날짜·모델·프롬프트 버전을 함께 적습니다 (CLAUDE.md §12).
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.action_items.extraction import PROMPT_VERSION, extract_action_items  # noqa: E402
from app.action_items.openai_client import OpenAIStructuredLLM  # noqa: E402

CASES = ROOT / "tests/backend/action_items/extraction_cases.json"
FIELDS = ("evidence_type_codes", "product_code", "lot_code", "change_number")


def _same_when_split(got: list[dict], case: dict) -> bool:
    """accept_counts에 있는 다른 개수로 나눈 경우: 증빙 유형을 이어 붙인 순서와 범위가 같으면 일치로 봄."""
    if len(got) == len(case["expected"]) or len(got) not in case.get("accept_counts", []):
        return False
    flat = lambda rows: [code for r in rows for code in r["evidence_type_codes"]]  # noqa: E731
    scopes = {tuple(r[f] for f in FIELDS[1:]) for r in got + case["expected"]}
    return flat(got) == flat(case["expected"]) and len(scopes) == 1


def main() -> int:
    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    llm = OpenAIStructuredLLM()
    passed = 0
    print(f"date={date.today()} model={llm.model} prompt={PROMPT_VERSION} cases={len(cases)}")
    for c in cases:
        res = extract_action_items(c["text"], llm)
        got = [{f: getattr(i, f) for f in FIELDS} for i in res.items]
        ok = got == c["expected"] or _same_when_split(got, c)
        passed += ok
        print(f"\n[{'PASS' if ok else 'FAIL'}] {c['id']}  {c['text']}")
        for i in res.items:
            print(f"   - {i.title} | {i.evidence_type_codes} | {i.product_code} / {i.lot_code} / {i.change_number}")
        if res.corrections:
            print(f"   규칙 보정: {res.corrections}")
        if not ok:
            print(f"   기대: {c['expected']}")
    print(f"\n결과: {passed}/{len(cases)} 일치")
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
