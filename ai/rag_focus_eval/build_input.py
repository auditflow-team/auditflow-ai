"""고정 평가 입력 만들기 (한 번만 실행, 결과 JSON을 커밋해 월요일 비교에 그대로 씀).

입력 (로컬 E2E 분석 산출물, 저장소에는 없음 — ``/storage``는 gitignore):
- ``source_eval_input.json``  dev38 중 Jev가 EVIDENCE_ANSWER로 보낸 38건의 운영 request_text
- ``section_eval_results.json`` 같은 38건의 B0 Top 5 문서 키(고정)와 Gold 근거의 소제목 라벨(strict / corrected)

출력: 문서 본문·청크·인용은 넣지 않습니다. 질문 문장(Gold Set에 이미 있음), Top 5 문서 키, 정답 소제목 이름만.
기존 Gold Set·평가 결과 파일은 읽기만 합니다.

    python -m rag_focus_eval.build_input --source <source_eval_input.json> --sections <section_eval_results.json> \
        --out ai/rag_focus_eval/data/focus_eval_input_v1.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

NONE_LABEL = "(none)"  # section_eval_results의 '소제목 없음(문서 머리말)' 표기 → JSON null


def _section(name: str):
    return None if name == NONE_LABEL else name


def build(source: dict, sections: dict) -> dict:
    by_id = {(i["candidate_id"], i["item_no"]): i for i in source["items"]}
    items = []
    for row in sections["rows"]:
        src = by_id[(row["candidate_id"], row["item_no"])]
        labels: dict[str, dict] = {}
        for g in row["gold"]:
            if g["doc"] not in row["top5"] or not g["sections_corrected"]:
                continue  # Top 5 밖의 정답 문서, 소제목으로 옮길 수 없는 Gold는 라벨 없음
            lab = labels.setdefault(g["doc"], {"strict": set(), "corrected": set()})
            lab["strict"].update(g["sections_strict"])
            lab["corrected"].update(g["sections_corrected"])
        items.append({
            "candidate_id": row["candidate_id"], "item_no": row["item_no"], "split": row["split"], "request_text": src["request_text"],
            "top5": list(row["top5"]),
            "labels": {doc: {k: sorted((_section(s) for s in v), key=lambda x: (x is not None, x or ""))
                             for k, v in lab.items()} for doc, lab in labels.items()},
        })
    return {"version": "focus-eval-input-v1", "session": source.get("session"), "items": items,
            "note": "B0 Top 5 frozen from the local E2E run (2026-11-14). labels: section names only; null = document header."}


def build_gold_quotes(source: dict, eval_input: dict) -> dict:
    """라벨 쌍(입력 파일의 labels)마다 기존 Gold Set의 근거 인용문을 그대로 옮깁니다 (Evidence Localization 채점용).
    새 라벨을 만들지 않고, 라벨 없는 문서의 인용은 넣지 않습니다. 키: "후보ID#항목번호#문서키"."""
    by_id = {(i["candidate_id"], i["item_no"]): i for i in source["items"]}
    quotes = {}
    for it in eval_input["items"]:
        gold = by_id[(it["candidate_id"], it["item_no"])]["gold"]
        for doc_key in it["labels"]:
            qs = [g["quote"] for g in gold if g["doc_id"] == doc_key and g.get("quote")]
            if qs:
                quotes[f"{it['candidate_id']}#{it['item_no']}#{doc_key}"] = qs
    return {"version": "focus-eval-gold-quotes-v1", "for_input": eval_input.get("version"), "quotes": quotes,
            "note": "Gold Set 근거 인용문 원문 그대로 (라벨 쌍만). 일부는 페이지 전체·다음 소제목 번호가 섞여 있음 — 20자 연속 일치로 채점."}


def build_gold_pages(source: dict, eval_input: dict) -> dict:
    """라벨 쌍마다 기존 Gold Set의 근거 페이지를 그대로 옮깁니다 (출처 페이지 채점용). 새 라벨이 아님."""
    by_id = {(i["candidate_id"], i["item_no"]): i for i in source["items"]}
    pages = {}
    for it in eval_input["items"]:
        gold = by_id[(it["candidate_id"], it["item_no"])]["gold"]
        for doc_key in it["labels"]:
            ps = sorted({g["page"] for g in gold if g["doc_id"] == doc_key and isinstance(g.get("page"), int)})
            if ps:
                pages[f"{it['candidate_id']}#{it['item_no']}#{doc_key}"] = ps
    return {"version": "focus-eval-gold-pages-v1", "for_input": eval_input.get("version"), "pages": pages,
            "note": "Gold Set 근거 페이지 그대로 (라벨 쌍만)."}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True)
    ap.add_argument("--sections", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--gold-quotes-out", help="라벨 쌍의 Gold 근거 인용문 파일 (입력 파일은 바꾸지 않음)")
    ap.add_argument("--gold-pages-out", help="라벨 쌍의 Gold 근거 페이지 파일 (입력 파일은 바꾸지 않음)")
    a = ap.parse_args(argv)
    source = json.loads(Path(a.source).read_text(encoding="utf-8"))
    out = build(source, json.loads(Path(a.sections).read_text(encoding="utf-8")))
    if a.gold_pages_out:
        gp = build_gold_pages(source, json.loads(Path(a.out).read_text(encoding="utf-8")))
        Path(a.gold_pages_out).write_text(json.dumps(gp, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"gold page pairs={len(gp['pages'])}")
        return 0
    if a.gold_quotes_out:
        gq = build_gold_quotes(source, json.loads(Path(a.out).read_text(encoding="utf-8")))  # 이미 고정된 입력 기준
        Path(a.gold_quotes_out).write_text(json.dumps(gq, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"gold quote pairs={len(gq['quotes'])}")
        return 0
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    n_pairs = sum(len(i["labels"]) for i in out["items"])
    print(f"items={len(out['items'])} documents={sum(len(i['top5']) for i in out['items'])} labelled_pairs={n_pairs}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
