"""[EXPERIMENT] 저장된 GPT v3 응답으로 운영 v3.1 · x1 · x3 · s0 · s1 오프라인 재평가 + 변형 반례. 모델·네트워크 호출 없음.

    python -m rag_focus_eval.offline_v3s <run.json> <gold_quotes.json> <out.json>   # DATABASE_URL·DOCUMENT_STORAGE_PATH·SEARCH_CORPUS_* 필요

변형 M1~M7은 offline_v3x와 같음. 추가 (대상·속성·값 혼동):
- M8_DOC_LABEL   값 앞 라벨을 **같은 문서 근거에서 다른 값에 붙은 라벨**로 (운영은 라벨이 근거에 있어 통과하는 유형)
- M9_ATTR_SWAP   값 앞 속성 종류 낱말 바꿈 (목표→허용, 허용·규격·기준→목표, 계획·예정·예시→실제, 실제·실측·결과→목표, 현행↔이전 개정)
- M10_UNIT       값 단위 바꿈 (%→분, 분→시간, 주→개월 …)
- M11_PLAN_AS_RECORD 근거가 계획·절차 서술(예시·예정·~한다, 기록 표지 없음)인 문장의 끝을 '…에 승인됐다'로
주의: M8은 s1의 라벨-값 관계 추출, M11은 s1의 계획/기록 표지와 같은 규칙으로 '틀린 문장'을 골라 만들므로 s1 성능이
**과대평가**됩니다(순환). M9·M10은 텍스트 치환이라 덜 순환적이지만 기계적 변형이며 실제 모델 오류 분포와 다를 수 있습니다.
'common' = 원래 요약을 모든 검증기가 통과시킨 문서에서 만든 변형만(어느 검증기가 원래 요약의 과차단 덕분에 변형도
공짜로 막는 효과를 뺀 공정 비교). '설계 문항' = 원문 대조·규칙 설계에 쓴 질문 ID. 나머지는 '설계에 안 쓴 문항'(같은 실행 결과 안의 약한 홀드아웃).
"""

from __future__ import annotations

import copy
import json
import os
import re
import sys

from rag_focus_eval import validator_v3s as S
from rag_focus_eval.evaluate import documents_by_key, evidence_hit, gold_quote_key
from rag_focus_eval.offline_v3x import mutations as mutations_x
from rag_service.answer import ANSWERED
from rag_service.document_focus import MAX_SENTENCE, build_lines, build_sections

VALIDATORS = (None, "x1", "x3", "s0", "s1")
NAME = {v: (v or "v3.1") for v in VALIDATORS}
DESIGN_QIDS = {"G049", "G051", "G052", "G056", "G059", "G086", "G088", "G094", "G095", "G098", "G104", "G107", "G110"}
CLASS_SWAP = {"TARGET": "허용", "LIMIT": "목표", "PLAN": "실제", "ACTUAL": "목표"}
UNIT_SWAP = {"%": "분", "분": "시간", "시간": "분", "주차": "개월", "주": "개월", "개월": "주", "일": "주", "개": "건", "건": "개", "°C": "%"}
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def mutations_s(raw: dict, lines) -> dict:
    sents = raw.get("summary_sentences") or []
    if not sents:
        return {}
    s0 = sents[0]
    t = s0.get("text") or ""
    ev_ids = set(s0.get("evidence_lines") or [])
    evidence = [ln for ln in lines if ln.line_no in ev_ids]
    R = S.evidence_relations(evidence, lines)
    vs = S.values(t)
    out = {}

    def with_text(new):
        if not new or new == t or len(new) > MAX_SENTENCE:
            return None
        r = copy.deepcopy(raw)
        r["summary_sentences"][0]["text"] = new
        return r

    for v in vs:  # M8
        if not v.words:
            continue
        w1, mine = v.words[-1], R.labels.get(v.value, set())
        cand = sorted(lab for lab, vals in R.label_vals.items()
                      if vals - {v.value} and lab not in mine and not any(S._fuzzy(lab, m) for m in mine) and not S._fuzzy(lab, w1))
        i = t.rfind(w1, 0, v.start)
        if cand and i >= 0:
            out["M8_DOC_LABEL"] = with_text(t[:i] + cand[0] + t[i + len(w1):])
            break
    for v in vs:  # M9
        sv = [n for n, rx in (("CURRENT", S.CURRENT_RE), ("PREVIOUS", S.PREVIOUS_RE)) if rx.search(v.clause)]
        if sv:
            rx = S.CURRENT_RE if sv[0] == "CURRENT" else S.PREVIOUS_RE
            m = rx.search(v.clause)
            a = v.start - len(v.clause) + m.start()
            out["M9_ATTR_SWAP"] = with_text(t[:a] + ("이전 개정" if sv[0] == "CURRENT" else "현행") + t[a + len(m.group(0)):])
            break
        hit = None
        for w in reversed(v.words):
            c = S.attr_class(w)
            if c:
                hit = (w, c)
                break
        if hit:
            w, c = hit
            key = next(k for name, keys in S.ATTR_CLASSES if name == c for k in keys if k in w.lower())
            i = t.lower().rfind(key, 0, v.start)
            if i >= 0:
                out["M9_ATTR_SWAP"] = with_text(t[:i] + CLASS_SWAP[c] + t[i + len(key):])
                break
    for v in vs:  # M10
        m = S.HANGUL_UNIT.match(t, v.end) or S.LATIN_UNIT.match(t, v.end)
        if m and m.group(1) in UNIT_SWAP:
            a = m.start(1)
            out["M10_UNIT"] = with_text(t[:a] + UNIT_SWAP[m.group(1)] + t[m.end(1):])
            break
    ev_all = " ".join(ln.text for ln in evidence)
    if DATE.search(t) and S.PLAN_MARK.search(ev_all) and not S.RECORD_MARK.search(ev_all):  # M11
        new = re.sub(r"(으로|로)?\s*(설정한다|정한다|진행한다|한다|이다|입니다|였다|된다)\.?\s*$", "에 승인됐다.", t)
        out["M11_PLAN_AS_RECORD"] = with_text(new)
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
    rows, reproduced, judged = [], 0, 0
    mut = {"all": {}, "holdout": {}, "common": {}}
    regressions = []  # 운영 v3.1은 막는데 후보가 통과시킨 변형 반례 (문장은 storage 출력에만)
    for r in run["rows"]:
        raw = r.get("raw")
        design = r["candidate_id"] in DESIGN_QIDS
        rec = {"id": f"{r['candidate_id']}#{r['item_no']}", "doc": r["doc_key"], "labelled": r["labelled"], "design": design,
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
            res = S.validate_variant(raw, lines, pages, r["request_text"], v)
            ev_text = "\n".join(ln.text for ln in res.evidence)
            rec[NAME[v]] = {"status": res.status, "reason": res.reason, "sources": [[s.section_path, s.page] for s in res.sources],
                            "hit": evidence_hit(ev_text, g) if g else None, "check": res.detail.get("check")}
        reproduced += [rec["v3.1"]["status"], rec["v3.1"]["reason"]] == rec["stored"]
        rows.append(rec)
        if any(rec[NAME[v]]["status"] == ANSWERED for v in VALIDATORS):
            ms = {**mutations_x(raw, lines, r["request_text"]), **mutations_s(raw, lines)}
            for kind, mraw in ms.items():
                res = {NAME[v]: S.validate_variant(mraw, lines, pages, r["request_text"], v).status == ANSWERED for v in VALIDATORS}
                for n in ("x3", "s0", "s1"):
                    if res[n] and not res["v3.1"]:
                        regressions.append({"id": rec["id"], "doc": rec["doc"], "kind": kind, "validator": n,
                                            "text": mraw["summary_sentences"][0]["text"] if kind not in ("M2_OTHER_SEC", "M3_INVENTED") else mraw["summary_sentences"][-1]["text"]})
                common = all(rec[NAME[v]]["status"] == ANSWERED for v in VALIDATORS)  # 원래 요약을 모든 검증기가 통과시킨 문서만 (공정 비교)
                for scope in ("all", *(("holdout",) if not design else ()), *(("common",) if common else ())):
                    m = mut[scope].setdefault(kind, {"cases": 0, **{f"{n}_passed": 0 for n in NAME.values()}})
                    m["cases"] += 1
                    for n, passed in res.items():
                        m[f"{n}_passed"] += passed

    def stats(n, subset):
        lab = [x for x in subset if x["labelled"]]
        strict = [x for x in lab if x["gold_strict"]]
        src = lambda x: x[n]["status"] == ANSWERED and any(s[0] in x["gold"] for s in x[n]["sources"])
        base_ok = [x for x in subset if x["v3.1"]["status"] == ANSWERED]
        return {"answered": sum(x[n]["status"] == ANSWERED for x in subset), "judged": sum(x[n]["status"] in (ANSWERED, "UNVERIFIED") for x in subset),
                "source_recall_corrected": f"{sum(map(src, lab))}/{len(lab)}", "source_recall_strict": f"{sum(map(src, strict))}/{len(strict)}",
                "screen_correct_auto": sum(src(x) and bool(x[n]["hit"]) for x in lab),
                "newly_blocked_vs_v3.1": sum(x[n]["status"] != ANSWERED for x in base_ok),
                "newly_passed_vs_v3.1": sum(x[n]["status"] == ANSWERED and x["v3.1"]["status"] != ANSWERED for x in subset),
                "reasons": dict(sorted({rs: sum(x[n]["status"] == "UNVERIFIED" and x[n]["reason"] == rs for x in subset)
                                       for rs in {x[n]["reason"] for x in subset if x[n]["status"] == "UNVERIFIED"}}.items()))}

    holdout = [x for x in rows if not x["design"]]
    summary = {"run": run["meta"]["label"], "prompt_version": run["meta"]["prompt_version"], "corpus_fingerprint": info.fingerprint,
               "rows": len(rows), "judged": judged, "v3.1_reproduces_stored": f"{reproduced}/{judged}",
               "design_qids": sorted(DESIGN_QIDS), "holdout_rows": len(holdout),
               "all": {NAME[v]: stats(NAME[v], rows) for v in VALIDATORS},
               "holdout": {NAME[v]: stats(NAME[v], holdout) for v in VALIDATORS},
               "mutations": mut,
               "mutation_regressions_vs_v3.1": [{k: r[k] for k in ("id", "doc", "kind", "validator")} for r in regressions]}
    flips = [x for x in rows if len({x[NAME[v]]["status"] for v in VALIDATORS}) > 1]
    summary["flips"] = [{"id": x["id"], "doc": x["doc"], "labelled": x["labelled"], "design": x["design"],
                         **{NAME[v]: [x[NAME[v]]["status"], x[NAME[v]]["reason"]] for v in VALIDATORS}} for x in flips]
    json.dump({"summary": summary, "rows": rows, "regression_text": regressions}, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in summary.items() if k != "flips"}, ensure_ascii=False, indent=1))
    print("FLIPS", len(flips))
    for f in summary["flips"]:
        print(f["id"], f["doc"], "L" if f["labelled"] else "-", "D" if f["design"] else "H",
              " | ".join(f"{NAME[v]}:{f[NAME[v]][0][:3]}/{f[NAME[v]][1]}" for v in VALIDATORS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
