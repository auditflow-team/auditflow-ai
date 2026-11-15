"""Document Focus Simple 평가기 — GPT·Qwen 공통 (DB·네트워크 없음). 판정 기준: ``JUDGE_RUBRIC.md``.

관련 내용 라벨: ``v4/data/role_labels_claude_v1.json``에서 INSUFFICIENT_EVIDENCE = 관련 없음, 나머지 = 관련 있음
(Claude Code LLM 잠정 라벨, 사람 검토 아님, 2026-11-15 v4 출력 전 동결). 역할 분류 정확도는 지표에 넣지 않습니다.

자동 지표: 관련 있음 → 요약 표시율 / 미요약률(관련 없음 표시·검증 실패로 미표시 구분) · 관련 없음 → 올바른 보류율 / 요약 노출 ·
부분 요약(문장 제외) · 출처(Gold 43쌍 소제목·페이지, 문장별 출처) · 지연·토큰·비용.
판정표 지표(``judge_metrics``): 관련 내용 정확 요약 비율 · 요약 사실 정확도 · 다른 대상 값 오귀속 · 값 종류 혼동 · 출처 정확도.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import time

from rag_service.document_focus import HEADER_LABEL, build_sections
from rag_focus_eval.simple.focus_simple import NO_RELATED, SUMMARY, UNVERIFIED
from rag_service.answer import UNAVAILABLE

PRE_CALL = {"OUTSIDE_ACL", "DOCUMENT_VERSION_MISMATCH", "EXTERNAL_DOC_TRANSFER_BLOCKED", "PAGE_SOURCE_ERROR", "AMBIGUOUS_SECTIONS",
            "PROMPT_NOT_FROZEN"}
CONF = {"H": {"H"}, "HM": {"H", "M"}, "ALL": {"H", "M", "L"}}
JUDGE = ("fact_accuracy", "relevance", "target_attribution", "value_type", "source_accuracy")
UNREVIEWED = "UNREVIEWED"


def file_sha256(path) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def documents_by_key(chunks) -> dict:
    out = {}
    for c in chunks:
        d = c.document
        prev = out.setdefault(d.doc_key, (d.ref, d.title))
        if prev[0] != d.ref:
            raise ValueError(f"{d.doc_key}: more than one current version")
    return out


class Hit:
    def __init__(self, document, title, doc_key):
        self.document, self.title, self.doc_key = document, title, doc_key


def run_eval(items, service, chunks, page_source, *, budget=None, on_item=None, gold_pages=None) -> dict:
    docs = documents_by_key(chunks)
    gold_pages = gold_pages or {}
    rows, walls, stopped = [], [], None
    for n, item in enumerate(items):
        if budget is not None and not budget(rows):
            stopped = f"budget reached before item {n + 1}"
            break
        iid = f"{item['candidate_id']}#{item['item_no']}"
        hits = [Hit(*docs[k], k) for k in item["top5"]]
        t0 = time.perf_counter()
        res = service.run(chunks, page_source, item["request_text"], hits, [h.document.document_id for h in hits], item_id=iid)
        walls.append(round((time.perf_counter() - t0) * 1000, 1))
        for rank, (key, hit, f) in enumerate(zip(item["top5"], hits, res), start=1):
            lab = item["labels"].get(key)
            rows.append({"item": iid, "rank": rank, "doc_key": key, "request_text": item["request_text"],
                         "labelled": lab is not None, "gold_corrected": lab["corrected"] if lab else [],
                         "gold_strict": lab["strict"] if lab else [],
                         "gold_pages": gold_pages.get(f"{item['candidate_id']}#{item['item_no']}#{key}", []) if lab else [],
                         "status": f.status, "reason": f.reason, "message": f.message, "partial": f.partial,
                         "sentences": list(f.sentences), "sources": list(f.sources),
                         "raw": (f.meta or {}).get("raw"), "dropped": (f.meta or {}).get("dropped") or [],
                         "evidence_text": (f.meta or {}).get("evidence_text"), "model": f.model,
                         "input_tokens": f.input_tokens, "output_tokens": f.output_tokens, "latency_ms": f.latency_ms,
                         "finish_reason": f.finish_reason, "prompt_sha256": f.prompt_sha256, "prompt_chars": f.prompt_chars,
                         "called": (f.status != UNAVAILABLE and f.reason not in PRE_CALL) or f.reason == "MODEL_ERROR"})
        if on_item:
            on_item(n + 1)
    return {"rows": rows, "top5_wall_ms": walls, "stopped": stopped}


def _r(n, d):
    return round(n / d, 3) if d else None


def _c(n, d):
    return {"n": n, "of": d, "rate": _r(n, d)}


def _pct(v, q):
    v = sorted(x for x in v if x is not None)
    return v[min(len(v) - 1, max(0, math.ceil(q * len(v)) - 1))] if v else None


def load_relevance_labels(path) -> dict:
    data = json.loads(open(path, encoding="utf-8").read())
    return {(r["item"], r["doc"]): {"related": r["role"] != "INSUFFICIENT_EVIDENCE", "confidence": r["confidence"], "role": r["role"]}
            for r in data["labels"]}


def coverage_metrics(rows, labels) -> dict:
    out = {}
    for name, confs in CONF.items():
        rel = [r for r in rows if (r["item"], r["doc_key"]) in labels and labels[(r["item"], r["doc_key"])]["confidence"] in confs
               and r["status"] != UNAVAILABLE]
        yes = [r for r in rel if labels[(r["item"], r["doc_key"])]["related"]]
        no = [r for r in rel if not labels[(r["item"], r["doc_key"])]["related"]]
        out[name] = {
            "documents": len(rel), "related": len(yes), "not_related": len(no),
            "related_summarized": _c(sum(r["status"] == SUMMARY for r in yes), len(yes)),
            "related_not_summarized": _c(sum(r["status"] != SUMMARY for r in yes), len(yes)),
            "related_not_summarized_breakdown": {s: sum(r["status"] == s for r in yes) for s in (NO_RELATED, UNVERIFIED)},
            "not_related_correct_hold": _c(sum(r["status"] == NO_RELATED for r in no), len(no)),
            "not_related_summarized": _c(sum(r["status"] == SUMMARY for r in no), len(no)),
        }
    return out


def status_metrics(rows) -> dict:
    st, rs, dr = {}, {}, {}
    for r in rows:
        st[r["status"]] = st.get(r["status"], 0) + 1
        if r["reason"]:
            rs[r["reason"]] = rs.get(r["reason"], 0) + 1
        for d in r.get("dropped") or []:
            dr[d["reason"]] = dr.get(d["reason"], 0) + 1
    shown = [r for r in rows if r["status"] == SUMMARY]
    return {"status_counts": st, "reason_counts": rs, "dropped_sentence_reasons": dr,
            "summaries_partial": sum(r["partial"] for r in shown), "sentences_shown": sum(len(r["sentences"]) for r in shown),
            "sentences_dropped_in_shown": sum(len(r["dropped"]) for r in shown), "documents_per_item": 5,
            "items": len({r["item"] for r in rows}), "documents": len(rows)}


def source_metrics(rows) -> dict:
    lab = [r for r in rows if r["labelled"]]
    strict = [r for r in lab if r["gold_strict"]]
    secs = lambda r: [s[0] for s in r["sources"]]
    hit = lambda r, k: r["status"] == SUMMARY and any(s in r[k] for s in secs(r))
    shown_lab = [r for r in lab if r["status"] == SUMMARY and r["sources"]]
    sents = [s for r in rows if r["status"] == SUMMARY for s in r["sentences"]]
    return {"gold_pairs": len(lab), "gold_pairs_summarized": sum(r["status"] == SUMMARY for r in lab),
            "source_section_recall_corrected": _c(sum(hit(r, "gold_corrected") for r in lab), len(lab)),
            "source_section_recall_strict": _c(sum(hit(r, "gold_strict") for r in strict), len(strict)),
            "source_section_precision_mean": _r(sum(sum(s in r["gold_corrected"] for s in secs(r)) / len(secs(r)) for r in shown_lab),
                                                len(shown_lab)),
            "source_page_recall": _c(sum(r["status"] == SUMMARY and any(s[1] in r["gold_pages"] for s in r["sources"])
                                         for r in lab if r["gold_pages"]), sum(bool(r["gold_pages"]) for r in lab)),
            "sentences_with_source": _c(sum(bool(s.get("sources")) for s in sents), len(sents)),
            "multi_section_summaries": sum(len({s[0] for s in r["sources"]}) > 1 for r in rows if r["status"] == SUMMARY),
            "no_related_with_sources": sum(r["status"] != SUMMARY and bool(r["sources"]) for r in rows)}


def usage_metrics(rows, walls, *, price_in=None, price_out=None, num_ctx=None, max_output=None) -> dict:
    called = [r for r in rows if r["called"]]
    tin = [r["input_tokens"] for r in called if r["input_tokens"] is not None]
    tout = [r["output_tokens"] for r in called if r["output_tokens"] is not None]
    lat = [r["latency_ms"] for r in called]
    fin = {}
    for r in called:
        fin[str(r.get("finish_reason"))] = fin.get(str(r.get("finish_reason")), 0) + 1
    cost = round(sum(tin) * price_in / 1e6 + sum(tout) * price_out / 1e6, 4) if price_in is not None and price_out is not None else None
    return {"called": len(called), "latency_ms_per_document": {"p50": _pct(lat, .5), "p95": _pct(lat, .95), "max": _pct(lat, 1)},
            "latency_ms_per_top5": {"p50": _pct(walls, .5), "p95": _pct(walls, .95), "max": _pct(walls, 1)},
            "tokens": {"input_total": sum(tin), "output_total": sum(tout), "input_mean": _r(sum(tin), len(tin)),
                       "output_mean": _r(sum(tout), len(tout)), "max_input": max(tin) if tin else None,
                       "max_output": max(tout) if tout else None},
            "finish_reasons": fin, "output_truncated": fin.get("length", 0), "context_overflow": fin.get("context_overflow", 0),
            "num_ctx": num_ctx, "max_output_tokens": max_output,
            "near_context_limit": sum(t + (max_output or 0) > num_ctx for t in tin) if num_ctx else None,
            "cost_usd": cost, "price_per_m": {"input": price_in, "output": price_out}}


def all_metrics(rows, walls, labels, **kw) -> dict:
    return {"status": status_metrics(rows), "coverage": coverage_metrics(rows, labels), "sources": source_metrics(rows),
            "usage": usage_metrics(rows, walls, **kw)}


FIELDS = ["item", "doc_key", "rank", "request_text", "label_related", "label_confidence", "gold_pair", "gold_sections", "partial",
          "sentences", "sources", "evidence_text", *JUDGE, "final", "error_type", "judge_note", "judge"]


def write_judge_csv(rows, labels, path, *, run_label) -> int:
    data = []
    for r in rows:
        if r["status"] != SUMMARY:
            continue
        lab = labels.get((r["item"], r["doc_key"])) or {}
        data.append({"item": r["item"], "doc_key": r["doc_key"], "rank": r["rank"], "request_text": r["request_text"],
                     "label_related": "" if not lab else ("Y" if lab["related"] else "N"), "label_confidence": lab.get("confidence", ""),
                     "gold_pair": "Y" if r["labelled"] else "N",
                     "gold_sections": " | ".join(HEADER_LABEL if s is None else s for s in r["gold_corrected"]),
                     "partial": "Y" if r["partial"] else "N",
                     "sentences": " / ".join(f"{s['text']} ← L{s['lines']} {s['sources']}" for s in r["sentences"]),
                     "sources": " | ".join(f"{HEADER_LABEL if s is None else s} p.{p}" for s, p in r["sources"]),
                     "evidence_text": r["evidence_text"] or "", **{c: UNREVIEWED for c in JUDGE}, "final": UNREVIEWED,
                     "error_type": "", "judge_note": "", "judge": f"UNREVIEWED ({run_label})"})
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(data)
    return len(data)


def judge_metrics(judged, *, related_total=None) -> dict:
    """PASS/FAIL로 채운 칸만 분모 (UNREVIEWED·NA 제외). final=PASS → 정확한 요약."""
    v = lambda r, k: (r.get(k) or "").strip().upper()
    done = [r for r in judged if v(r, "final") in ("PASS", "FAIL", "REVIEW_REQUIRED")]
    ev = [r for r in done if v(r, "final") in ("PASS", "FAIL")]
    rel = [r for r in ev if v(r, "label_related") == "Y"]
    crit = lambda k: _c(sum(v(r, k) == "PASS" for r in done), sum(v(r, k) in ("PASS", "FAIL") for r in done))
    return {"judged": len(done), "unreviewed": len(judged) - len(done),
            "summary_accuracy_shown": _c(sum(v(r, "final") == "PASS" for r in ev), len(ev)),
            "review_required": sum(v(r, "final") == "REVIEW_REQUIRED" for r in done),
            "related_accurate_summary_among_shown": _c(sum(v(r, "final") == "PASS" for r in rel), len(rel)),
            "related_accurate_summary_among_all_related": (_c(sum(v(r, "final") == "PASS" for r in rel), related_total)
                                                           if related_total else None),
            "fact_errors": sum(v(r, "fact_accuracy") == "FAIL" for r in done),
            "target_misattribution": sum(v(r, "target_attribution") == "FAIL" for r in done),
            "value_type_confusion": sum(v(r, "value_type") == "FAIL" for r in done),
            "source_errors": sum(v(r, "source_accuracy") == "FAIL" for r in done),
            **{f"{k}_pass": crit(k) for k in JUDGE}}


def compare_runs(a, b) -> dict:
    keys = ("contract", "input_sha256", "corpus_fingerprint", "labels_sha256", "frozen_prompts_sha256")
    diff = [k for k in keys if a["meta"].get(k) != b["meta"].get(k)]
    if diff:
        raise ValueError(f"runs are not comparable (different {', '.join(diff)})")
    ra = {(r["item"], r["doc_key"]): r["status"] for r in a["rows"]}
    rb = {(r["item"], r["doc_key"]): r["status"] for r in b["rows"]}
    both = sorted(set(ra) & set(rb))
    return {"a": a["meta"]["label"], "b": b["meta"]["label"], "metrics": {"a": a["metrics"], "b": b["metrics"]},
            "documents_compared": len(both), "same_status": sum(ra[k] == rb[k] for k in both)}
