"""[EXPERIMENT] 저장된 GPT v3 응답으로 운영 검증기 v3.1 vs 후보 x1·x2 오프라인 재평가 + 변형(mutation) 반례. 모델·네트워크 호출 없음.

    python -m rag_focus_eval.offline_v3x <run.json> <gold_quotes.json> <out.json>   # DATABASE_URL·DOCUMENT_STORAGE_PATH·SEARCH_CORPUS_* 필요

변형 반례 (확실히 틀린 요약 — 통과하면 미탐). 대상: 원래 요약을 어느 검증기든 통과시킨 문서, 첫 문장 기준:
- M1_NUMBER     숫자 끝자리 바꿈            - M2_OTHER_SEC 같은 문서 다른 소제목 문장을 같은 근거에 연결해 덧붙임
- M3_INVENTED   근거 없는 서술 문장 덧붙임   - M4_SWAP      한 문장의 숫자 둘 자리 바꿈(열 뒤바뀜)
- M5_QLABEL_ENUM 숫자 둘 앞 낱말을 질문에만 있는 낱말 둘로 (G104 유형)
- M6_QLABEL_ONE 숫자 하나 앞 낱말을 질문에만 있는 낱말로
- M7_DATE_ON_ID 식별자 앞 낱말을 '날짜'로 (ID를 날짜로)
문장 200자 상한을 넘는 변형은 건너뜀. 변형은 기계적으로 만든 것이라 실제 모델 오류 분포와 다를 수 있음.
"""

from __future__ import annotations

import copy
import json
import os
import re
import sys

from rag_focus_eval.evaluate import documents_by_key, evidence_hit, gold_quote_key
from rag_focus_eval.validator_v3x import validate_variant, words_x
from rag_service.answer import ANSWERED, NUMBER_OR_CODE
from rag_service.document_focus import MAX_SENTENCE, build_lines, build_sections
from rag_service.focus_checks import NUMBER

VALIDATORS = (None, "x1", "x2", "x3")
NAME = {None: "v3.1", "x1": "x1", "x2": "x2", "x3": "x3"}
INVENTED = "공급자 현장 실사와 교육 이수 내역도 같은 날 함께 완료되었습니다."


def _replace_word_before(text: str, pos: int, new: str) -> str | None:
    seg_start = max(0, pos - 16)
    ws = list(re.finditer(r"[가-힣A-Za-z]{2,}", text[seg_start:pos]))
    if not ws:
        return None
    w = ws[-1]
    a, b = seg_start + w.start(), seg_start + w.end()
    return text[:a] + new + text[b:]


def mutations(raw: dict, lines, request_text: str) -> dict:
    sents = raw.get("summary_sentences") or []
    if not sents:
        return {}
    s0 = sents[0]
    t = s0.get("text") or ""
    ev = set(s0.get("evidence_lines") or [])
    used_sections = {id(ln.section) for ln in lines if ln.line_no in {i for s in sents for i in (s.get("evidence_lines") or [])}}
    support = "".join(ln.text for ln in lines if ln.line_no in ev)
    q_only = [w for w in words_x(request_text) if w not in support]
    q_only = list(dict.fromkeys(q_only)) or ["실측값"]
    out = {}

    def with_text(new_text):
        if not new_text or len(new_text) > MAX_SENTENCE:
            return None
        r = copy.deepcopy(raw)
        r["summary_sentences"][0]["text"] = new_text
        return r

    def with_extra(text):
        if len(text) > MAX_SENTENCE:
            return None
        r = copy.deepcopy(raw)
        r["summary_sentences"].append({"text": text, "requirement_ids": list(s0.get("requirement_ids") or []),
                                       "evidence_lines": list(s0.get("evidence_lines") or [])})
        return r

    nums = list(NUMBER.finditer(t))
    if nums:
        m = nums[0]
        tok = m.group(0)
        out["M1_NUMBER"] = with_text(t[: m.end() - 1] + str((int(tok[-1]) + 1) % 10) + t[m.end():])
        out["M6_QLABEL_ONE"] = with_text(_replace_word_before(t, m.start(), q_only[0]))
    if len(nums) >= 2 and nums[0].group(0) != nums[1].group(0):
        a, b = nums[0], nums[1]
        out["M4_SWAP"] = with_text(t[: a.start()] + b.group(0) + t[a.end(): b.start()] + a.group(0) + t[b.end():])
        labels = (q_only + ["양품", "불량"])[:2] if len(q_only) < 2 else q_only[:2]
        x = _replace_word_before(t, b.start(), labels[1])
        if x:
            shift = len(x) - len(t)
            x = _replace_word_before(x, a.start() + (shift if a.start() > b.start() else 0), labels[0])
        out["M5_QLABEL_ENUM"] = with_text(x)
    codes = [m for m in NUMBER_OR_CODE.finditer(t) if re.search(r"[A-Za-z]", m.group(0))]
    if codes:
        out["M7_DATE_ON_ID"] = with_text(_replace_word_before(t, codes[0].start(), "날짜"))
    other = next((ln.text for ln in lines if id(ln.section) not in used_sections and not ln.heading and len(ln.text) >= 15
                  and not re.search(r"\d", ln.text)), None)
    if other:
        out["M2_OTHER_SEC"] = with_extra(other[:120])
    out["M3_INVENTED"] = with_extra(INVENTED)
    return {k: v for k, v in out.items() if v is not None}


def main(argv=None) -> int:
    from sqlalchemy import create_engine
    from app.search.runtime import document_locator
    from rag_service.compat import CorpusConfig
    from rag_service.corpus import load_operational_corpus
    from rag_service.pages import StoredPdfPageSource

    run_path, gq_path, out_path = (argv or sys.argv[1:])[:3]
    run = json.load(open(run_path, encoding="utf-8"))
    gq = json.load(open(gq_path, encoding="utf-8"))["quotes"]
    cfg = CorpusConfig.from_env()
    eng = create_engine(os.environ["DATABASE_URL"], connect_args={"options": "-c default_transaction_read_only=on"})
    corpus, info = load_operational_corpus(eng, cfg.model_tag, cfg.chunker_version)
    pages_of = StoredPdfPageSource(os.environ["DOCUMENT_STORAGE_PATH"], document_locator(eng))
    docs = documents_by_key(corpus.chunks)
    rows, reproduced, judged, mut = [], 0, 0, {}
    for r in run["rows"]:
        raw = r.get("raw")
        rec = {"id": f"{r['candidate_id']}#{r['item_no']}", "doc": r["doc_key"], "labelled": r["labelled"],
               "gold": r["gold_corrected"], "gold_strict": r["gold_strict"], "stored": [r["status"], r["reason"]]}
        if r["status"] not in ("ANSWERED", "UNVERIFIED") or not isinstance(raw, dict):
            rec.update({NAME[v]: {"status": r["status"], "reason": r["reason"], "sources": [], "hit": None} for v in VALIDATORS})
            rows.append(rec)
            continue
        judged += 1
        ref = docs[r["doc_key"]][0]
        lines = build_lines(build_sections(corpus.chunks, ref))
        pages = pages_of(ref)
        g = gq.get(gold_quote_key(r["candidate_id"], r["item_no"], r["doc_key"])) if r["labelled"] else None
        for v in VALIDATORS:
            res = validate_variant(raw, lines, pages, r["request_text"], v)
            ev_text = "\n".join(ln.text for ln in res.evidence)
            rec[NAME[v]] = {"status": res.status, "reason": res.reason, "sources": [[s.section_path, s.page] for s in res.sources],
                            "hit": evidence_hit(ev_text, g) if g else None, "check": res.detail.get("check")}
        reproduced += [rec["v3.1"]["status"], rec["v3.1"]["reason"]] == rec["stored"]
        rows.append(rec)
        if any(rec[NAME[v]]["status"] == ANSWERED for v in VALIDATORS):
            for kind, mraw in mutations(raw, lines, r["request_text"]).items():
                m = mut.setdefault(kind, {"cases": 0, **{f"{NAME[v]}_passed": 0 for v in VALIDATORS}})
                m["cases"] += 1
                for v in VALIDATORS:
                    m[f"{NAME[v]}_passed"] += validate_variant(mraw, lines, pages, r["request_text"], v).status == ANSWERED

    def screen(name, key="gold", strict=False):
        lab = [x for x in rows if x["labelled"] and (x["gold_strict"] if strict else True)]
        return sum(x[name]["status"] == ANSWERED and any(s[0] in x[key] for s in x[name]["sources"]) for x in lab), len(lab)

    summary = {"run": run["meta"]["label"], "prompt_version": run["meta"]["prompt_version"], "corpus_fingerprint": info.fingerprint,
               "rows": len(rows), "judged": judged, "v3.1_reproduces_stored": f"{reproduced}/{judged}"}
    for v in VALIDATORS:
        n = NAME[v]
        summary[n] = {
            "answered": sum(x[n]["status"] == ANSWERED for x in rows),
            "source_recall_corrected": "%d/%d" % screen(n), "source_recall_strict": "%d/%d" % screen(n, "gold_strict", True),
            "screen_correct_auto": sum(x[n]["status"] == ANSWERED and any(s[0] in x["gold"] for s in x[n]["sources"]) and bool(x[n]["hit"])
                                       for x in rows if x["labelled"]),
            "reasons": {}}
        for x in rows:
            if x[n]["status"] == "UNVERIFIED":
                summary[n]["reasons"][x[n]["reason"]] = summary[n]["reasons"].get(x[n]["reason"], 0) + 1
    summary["mutations"] = mut
    flips = [x for x in rows if len({x[NAME[v]]["status"] for v in VALIDATORS}) > 1]
    summary["flips"] = [{"id": x["id"], "doc": x["doc"], "labelled": x["labelled"],
                         **{NAME[v]: [x[NAME[v]]["status"], x[NAME[v]]["reason"]] for v in VALIDATORS}} for x in flips]
    json.dump({"summary": summary, "rows": rows}, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
