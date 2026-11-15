"""[EXPERIMENT] 저장된 GPT 응답으로 운영 검증기 vs 후보 c1 오프라인 재평가 + 변형(mutation) 반례. 모델·네트워크 호출 없음.

    python -m rag_focus_eval.offline_c1 <run.json> <out.json>     # DATABASE_URL·DOCUMENT_STORAGE_PATH·SEARCH_CORPUS_* 필요

변형 반례 (정답 라벨이 없어도 '틀린 답'임이 확실한 것 — 검증기가 통과시키면 미탐):
- M1_NUMBER    요약의 첫 숫자 끝자리를 바꿈 (근거와 다른 값)
- M2_OTHER_SEC 같은 문서의 **다른 소제목** 문장을 요약 끝에 덧붙임 (소제목 혼입)
- M3_INVENTED  근거에 없는 서술을 덧붙임
- M4_LABEL     첫 숫자 앞 라벨을 근거에 없는 낱말로 바꿈 (라벨 지어냄)
- M5_SWAP      숫자 앞 라벨 둘의 순서를 바꿈 (열 뒤바뀜 — c1의 알려진 한계)
변형 대상: 원래 요약을 c1과 운영 검증기 중 하나라도 통과시킨 문서. 요약 길이 상한을 넘으면 그 변형은 건너뜀(길이로 막힌 것은 셈에서 제외).
"""

from __future__ import annotations

import json
import os
import re
import sys

from rag_focus_eval.evaluate import documents_by_key
from rag_focus_eval.validator_c1 import NUMBER, VALIDATOR_VERSION, content_words, validate_variant

VARIANTS = ("c1", "c2", "c3", "v1b")
from rag_service.document_focus import ANSWERED, MAX_SUMMARY, build_lines, build_sections, validate_focus

INVENTED = " 공급자 현장 실사와 교육 이수 내역도 같은 날 함께 완료된 것으로 정리되어 있습니다."


def mutations(summary: str, other_sentence: str | None):
    out = {}
    m = NUMBER.search(summary)
    if m:
        tok = m.group(0)
        last = tok[-1]
        out["M1_NUMBER"] = summary[: m.end() - 1] + str((int(last) + 1) % 10) + summary[m.end():]
        before = summary[: m.start()]
        words = list(re.finditer(r"[가-힣A-Za-z]{2,}", before))
        if words:
            w = words[-1]
            out["M4_LABEL"] = summary[: w.start()] + "폐기예정량" + summary[w.end():]
    if other_sentence:
        out["M2_OTHER_SEC"] = summary.rstrip() + " " + other_sentence
    out["M3_INVENTED"] = summary.rstrip() + INVENTED
    pairs = list(re.finditer(r"([가-힣A-Za-z]{2,})(은|는|이|가)?\s*(\d+(?:[.,]\d+)*)", summary))
    if len(pairs) >= 2 and pairs[0].group(1) != pairs[1].group(1):
        a, b = pairs[0], pairs[1]
        s = summary
        s = s[: b.start(1)] + a.group(1) + s[b.end(1):]
        s = s[: a.start(1)] + b.group(1) + s[a.end(1):]
        out["M5_SWAP"] = s
    return {k: v for k, v in out.items() if len(v) <= MAX_SUMMARY}


def main(argv=None) -> int:
    from sqlalchemy import create_engine
    from app.search.runtime import document_locator
    from rag_service.compat import CorpusConfig
    from rag_service.corpus import load_operational_corpus
    from rag_service.pages import StoredPdfPageSource

    run_path, out_path = (argv or sys.argv[1:])[:2]
    run = json.load(open(run_path, encoding="utf-8"))
    cfg = CorpusConfig.from_env()
    eng = create_engine(os.environ["DATABASE_URL"], connect_args={"options": "-c default_transaction_read_only=on"})
    corpus, info = load_operational_corpus(eng, cfg.model_tag, cfg.chunker_version)
    pages_of = StoredPdfPageSource(os.environ["DOCUMENT_STORAGE_PATH"], document_locator(eng))
    docs = documents_by_key(corpus.chunks)

    rows, consistent, mut = [], 0, {}
    for r in run["rows"]:
        rec = {"id": f"{r['candidate_id']}#{r['item_no']}", "doc": r["doc_key"], "labelled": r["labelled"],
               "gold": r["gold_corrected"], "gold_strict": r["gold_strict"], "evidence_hit": r["evidence_hit"],
               "stored": [r["status"], r["reason"]]}
        if r["status"] not in ("ANSWERED", "UNVERIFIED") or r["raw_evidence_lines"] is None:
            rec.update(v1=rec["stored"], **{k: rec["stored"] for k in VARIANTS}, section=None)
            consistent += 1
            rows.append(rec)
            continue
        ref = docs[r["doc_key"]][0]
        lines = build_lines(build_sections(corpus.chunks, ref))
        pages = pages_of(ref)
        raw = {"status": "FOUND", "evidence_lines": r["raw_evidence_lines"], "answer_scope": r.get("answer_scope") or "FULL",
               "summary": r["raw_summary"] or ""}
        v1 = validate_focus(raw, lines, pages)
        res = {k: validate_variant(raw, lines, pages, r["request_text"], k) for k in VARIANTS}
        consistent += [v1[0], v1[1]] == rec["stored"]
        sec = v1[2].section_path if v1[2] else None
        rec.update(v1=[v1[0], v1[1]], **{k: [v[0], v[1]] for k, v in res.items()}, section_mapped=v1[2] is not None,
                   section=sec, diag={k: v[6] for k, v in res.items()}, summary=r["raw_summary"], evidence=r["evidence_text"])
        rows.append(rec)
        if v1[0] == ANSWERED or any(v[0] == ANSWERED for v in res.values()):
            ev_sections = {id(ln.section) for ln in lines if ln.line_no in set(r["raw_evidence_lines"])}
            other = next((ln.text for ln in lines if id(ln.section) not in ev_sections and not ln.heading
                          and len(ln.text) >= 15 and not NUMBER.search(ln.text) and content_words(ln.text)), None)
            for kind, text in mutations(raw["summary"], other[:60] if other else None).items():
                mr = {**raw, "summary": text}
                m = mut.setdefault(kind, {"cases": 0, "v1_passed": 0, **{f"{k}_passed": 0 for k in VARIANTS}})
                m["cases"] += 1
                m["v1_passed"] += validate_focus(mr, lines, pages)[0] == ANSWERED
                for k in VARIANTS:
                    m[f"{k}_passed"] += validate_variant(mr, lines, pages, r["request_text"], k)[0] == ANSWERED

    def screen(key, strict=False):
        lab = [x for x in rows if x["labelled"] and (x["gold_strict"] if strict else True)]
        gold = "gold_strict" if strict else "gold"
        return sum(x[key][0] == ANSWERED and x.get("section_mapped") and x["section"] in x[gold] for x in lab), len(lab)

    v1_ans = {(x["id"], x["doc"]) for x in rows if x["v1"][0] == ANSWERED}
    summary = {
        "validator": VALIDATOR_VERSION, "run": run["meta"]["label"], "prompt_version": run["meta"]["prompt_version"],
        "corpus_fingerprint": info.fingerprint, "rows": len(rows), "v1_reproduces_stored": f"{consistent}/{len(rows)}",
        "screen_corrected": {k: "%d/%d" % screen(k) for k in ("v1", *VARIANTS)},
        "screen_strict": {k: "%d/%d" % screen(k, True) for k in ("v1", *VARIANTS)},
        "screen_corrected_and_evidence_hit": {
            k: sum(x[k][0] == ANSWERED and x.get("section_mapped") and x["section"] in x["gold"] and bool(x["evidence_hit"])
                   for x in rows if x["labelled"]) for k in ("v1", *VARIANTS)},
        "answered": {k: {"total": len(a), "kept_from_v1": len(v1_ans & a), "v1_only": len(v1_ans - a), "new": len(a - v1_ans)}
                     for k, a in ((k, {(x["id"], x["doc"]) for x in rows if x[k][0] == ANSWERED}) for k in VARIANTS)},
        "reasons": {k: {} for k in VARIANTS}, "mutations": mut,
    }
    for x in rows:
        for k in VARIANTS:
            if x[k][0] == "UNVERIFIED":
                summary["reasons"][k][x[k][1]] = summary["reasons"][k].get(x[k][1], 0) + 1
    flips = [x for x in rows if any(x["v1"][0] != x[k][0] for k in VARIANTS)]
    json.dump({"summary": summary, "flips": flips, "rows": rows}, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
