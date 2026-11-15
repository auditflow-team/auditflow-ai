"""Document Focus v3 평가 핵심 — 운영 ``DocumentFocusService.run``을 그대로 호출하고 지표를 계산합니다 (DB·네트워크 없음).

공정 비교 조건 (``compare``가 확인): 같은 입력 파일 해시, 같은 프롬프트 버전, 같은 스키마, 같은 코퍼스 지문. 백엔드·모델만 다름.

라벨 (기존 Gold Set에서 옮긴 것만, 새로 만들지 않음): (Action Item, Top 5 문서) 43쌍의 정답 소제목(strict 34 / corrected 43),
Gold 근거 인용문(``data/focus_eval_gold_quotes_v1.json``)과 Gold 근거 페이지(``data/focus_eval_gold_pages_v1.json``).

v3는 출처가 여러 개일 수 있어 Section@1 하나로 평가하지 않습니다. 자동 지표 (라벨 43쌍):
- ``gold_evidence_coverage``      모델이 요구사항에 건 근거 줄(검증 전)이 Gold 근거 인용과 일치 — Gold 근거를 찾았는가
- ``evidence_line_precision``     모델 근거 줄 중 Gold 인용과 일치하는 줄의 비율 (평균, 근사 — Gold 인용이 근거 전부를 담지 않을 수 있음)
- ``evidence_section_recall``     근거 줄의 소제목 중 Gold 소제목이 있는가 (검증 전)
- ``source_section_recall``       화면 출처(ANSWERED)에 Gold 소제목이 있는가 (corrected / strict)
- ``source_section_precision``    화면 출처 중 Gold 소제목의 비율 (평균)
- ``source_page_recall``          화면 출처 페이지에 Gold 근거 페이지가 있는가
- ``screen_correct_auto``         ANSWERED + Gold 소제목이 출처에 있음 + 화면 근거가 Gold 인용과 일치 (요약 내용 정확성은 미포함)
- ``requirement_fill``            모델이 나눈 요구사항 중 근거를 찾은 비율 (자기 신고, 평균) · ``scope_overclaim`` 모델 FULL → 서버 PARTIAL
- ``auto_unsupported_claim_docs`` 문장 검사에서 막힌 문서 수(근거 없는 숫자·라벨·열·서술) / 요약을 낸 문서 — 자동 검출만, 사람 판정 아님
- 검증 통과율·사유, 지연 p50/p95, 토큰·비용, 로컬 Qwen 문맥 한도 근접 문서 수

사람 검토가 필요한 지표 (라벨 없음 — 만들어서 계산하지 않음): Groundedness, Relevance, Completeness, Identifier Accuracy,
Source Consistency, 검증기 정상 차단/오탐. ``review_rows`` 검토표 → ``review_metrics``.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
import difflib
import hashlib
import json
import math
import re
import time

from rag_service.document_focus import ANSWERED, HEADER_LABEL, NO_EVIDENCE, UNVERIFIED, build_sections

LOCAL_INPUT_LIMIT = 8192 - 512  # rag_service.local_backend OPTIONS num_ctx − num_predict
PRE_CALL_REASONS = {"OUTSIDE_ACL", "DOCUMENT_VERSION_MISMATCH", "EXTERNAL_DOC_TRANSFER_BLOCKED", "PAGE_SOURCE_ERROR", "AMBIGUOUS_SECTIONS"}
SENTENCE_REASONS = {"UNSUPPORTED_FACT", "UNSUPPORTED_LABEL", "QUESTION_LABEL", "COLUMN_MISMATCH", "LOW_SUPPORT", "JUDGMENT_EXPRESSION"}
EVIDENCE_MATCH_CHARS = 20  # Gold 인용문과 이 길이 이상(공백 무시) 연속으로 같으면 근거 일치. Gold나 근거가 더 짧으면 그 전체
MIN_EVIDENCE_CHARS = 8  # 이보다 짧은 근거(예: "Pass")는 Gold에 들어 있어도 일치로 보지 않음


@dataclass(frozen=True)
class EvalHit:
    """``DocumentFocusService``가 읽는 hit 속성만 (document, title)."""
    document: object
    title: str


def file_sha256(path) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def documents_by_key(chunks) -> dict:
    """코퍼스 청크에서 doc_key -> (DocRef, title). 같은 키에 버전이 둘이면 오류 (평가 입력이 모호해짐)."""
    out: dict = {}
    for c in chunks:
        d = c.document
        prev = out.setdefault(d.doc_key, (d.ref, d.title))
        if prev[0] != d.ref:
            raise ValueError(f"{d.doc_key}: more than one current version in the corpus")
    return out


def _squash(text) -> str:
    return re.sub(r"\s+", "", text or "")


def evidence_hit(evidence_text: str | None, gold_quotes) -> bool | None:
    """근거(줄들)가 Gold 근거 인용문 중 하나와 EVIDENCE_MATCH_CHARS자 이상 연속 일치하는가. Gold가 없으면 None(측정 불가)."""
    if not gold_quotes:
        return None
    e = _squash(evidence_text)
    if len(e) < MIN_EVIDENCE_CHARS:
        return False
    for q in gold_quotes:
        g = _squash(q)
        need = min(EVIDENCE_MATCH_CHARS, len(g), len(e))  # 짧은 표 행 근거(19자 등)가 Gold 안에 통째로 있으면 일치
        m = difflib.SequenceMatcher(None, g, e, autojunk=False).find_longest_match(0, len(g), 0, len(e))
        if need and m.size >= need:
            return True
    return False


def _label(section_label: str) -> str | None:
    return None if section_label == HEADER_LABEL else section_label


def gold_quote_key(candidate_id, item_no, doc_key) -> str:
    return f"{candidate_id}#{item_no}#{doc_key}"


def run_eval(items, service, chunks, page_source, *, limit=None, budget=None, on_item=None, gold_quotes=None,
             gold_pages=None) -> dict:
    """items(고정 입력)마다 Top 5를 DocRef로 풀어 ``service.run`` 1회 (문서당 독립 호출). 결과 행 + 화면당 wall time.

    ``budget(rows) -> bool``이 False면 다음 항목부터 멈춤(비용 상한). ``gold_quotes``·``gold_pages``: {gold_quote_key: [...]}."""
    docs = documents_by_key(chunks)
    gold_quotes, gold_pages = gold_quotes or {}, gold_pages or {}
    rows, walls, stopped = [], [], None
    for n, item in enumerate(items[:limit] if limit else items):
        if budget is not None and not budget(rows):
            stopped = f"budget reached before item {n + 1}"
            break
        missing = [k for k in item["top5"] if k not in docs]
        if missing:
            raise ValueError(f"{item['candidate_id']}: Top 5 documents not in the corpus: {missing}")
        hits = [EvalHit(*docs[k]) for k in item["top5"]]
        allowed = [h.document.document_id for h in hits]  # 오프라인 평가: 고정 Top 5 전부 허용 (운영 ACL은 API에서 그대로)
        t0 = time.perf_counter()
        result = service.run(chunks, page_source, item["request_text"], hits, allowed)
        walls.append(round((time.perf_counter() - t0) * 1000, 1))
        for rank, (key, hit, f) in enumerate(zip(item["top5"], hits, result), start=1):
            lab = item["labels"].get(key)
            meta = f.meta or {}
            raw = meta.get("raw") or {}
            k = gold_quote_key(item["candidate_id"], item.get("item_no"), key)
            gq = gold_quotes.get(k) if lab else None
            ev_lines = meta.get("evidence_text").split("\n") if meta.get("evidence_text") else []
            reqs = [r for r in (raw.get("requirements") or []) if isinstance(r, dict)]
            sents = [s for s in (raw.get("summary_sentences") or []) if isinstance(s, dict)]
            rows.append({
                "candidate_id": item["candidate_id"], "item_no": item.get("item_no"), "rank": rank, "doc_key": key,
                "request_text": item["request_text"], "n_sections": len(build_sections(chunks, hit.document)),
                "n_lines": meta.get("n_lines"),
                "labelled": lab is not None, "gold_strict": lab["strict"] if lab else [],
                "gold_corrected": lab["corrected"] if lab else [], "gold_pages": gold_pages.get(k, []) if lab else [],
                "status": f.status, "reason": f.reason, "summary": f.summary, "answer_scope": f.answer_scope,
                "sources": [[s.section_path, s.page] for s in f.sources],
                "evidence_lines": meta.get("evidence_lines") or [], "evidence_text": meta.get("evidence_text"),
                "evidence_sections": [_label(s) for s in meta.get("evidence_sections") or []],
                "shown_evidence_text": f.evidence_text,
                "evidence_hit": evidence_hit(meta.get("evidence_text"), gq) if lab else None,
                "shown_evidence_hit": evidence_hit(f.evidence_text, gq) if lab else None,
                "line_hits": [bool(evidence_hit(t, gq)) for t in ev_lines] if gq else [],
                "requirements": [{"id": r.get("id"), "text": r.get("text"), "status": r.get("status"), "lines": r.get("evidence_lines")}
                                 for r in reqs],
                "raw": raw or None,  # 모델 원출력 (검증기만 바꿀 때 재호출 없이 다시 채점하기 위해 — 결과 파일은 Git 밖)
                "sentences": [{"text": s.get("text"), "requirement_ids": s.get("requirement_ids"), "lines": s.get("evidence_lines")}
                              for s in sents],
                "model_scope": raw.get("answer_scope"), "verdict": meta.get("verdict") or {},
                "model": f.model, "input_tokens": f.input_tokens, "output_tokens": f.output_tokens, "latency_ms": f.latency_ms,
                "called": f.reason not in PRE_CALL_REASONS,
                "raw_summary": " ".join(s.get("text") or "" for s in sents) or None,
            })
        if on_item:
            on_item(n + 1, rows[-len(hits):])
    return {"rows": rows, "top5_wall_ms": walls, "stopped": stopped}


def _pct(values, q):
    v = sorted(x for x in values if x is not None)
    if not v:
        return None
    return v[min(len(v) - 1, max(0, math.ceil(q * len(v)) - 1))]


def _ratio(num, den):
    return round(num / den, 3) if den else None


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 3) if xs else None


def _count(num, den):
    return {"n": num, "of": den, "rate": _ratio(num, den)}


def metrics(rows, top5_wall_ms, *, price_in_per_m=None, price_out_per_m=None) -> dict:
    lab = [r for r in rows if r["labelled"]]
    strict = [r for r in lab if r["gold_strict"]]
    unlab = [r for r in rows if not r["labelled"]]
    called = [r for r in rows if r["called"]]
    answered = [r for r in rows if r["status"] == ANSWERED]
    judged = [r for r in rows if r["status"] in (ANSWERED, UNVERIFIED)]
    with_gold = [r for r in lab if r["evidence_hit"] is not None]
    src_secs = lambda r: [s[0] for s in r["sources"]]

    def src_hit(r, key):
        return r["status"] == ANSWERED and any(s in r[key] for s in src_secs(r))

    tin = [r["input_tokens"] for r in called if r["input_tokens"] is not None]
    tout = [r["output_tokens"] for r in called if r["output_tokens"] is not None]
    cost = None
    if price_in_per_m is not None and price_out_per_m is not None:
        cost = round(sum(tin) * price_in_per_m / 1e6 + sum(tout) * price_out_per_m / 1e6, 4)
    statuses, reasons = {}, {}
    for r in rows:
        statuses[r["status"]] = statuses.get(r["status"], 0) + 1
        if r["reason"]:
            reasons[r["reason"]] = reasons.get(r["reason"], 0) + 1
    lat = [r["latency_ms"] for r in called]
    summarised = [r for r in rows if r["status"] in (ANSWERED, UNVERIFIED) and r["sentences"]]
    lab_ans = [r for r in lab if r["status"] == ANSWERED]
    reqs = [r for r in rows if r["requirements"]]
    return {
        "items": len(top5_wall_ms), "documents": len(rows), "called": len(called), "labelled_pairs": len(lab),
        "strict_pairs": len(strict), "gold_quote_pairs": len(with_gold),
        "status_counts": statuses, "reason_counts": reasons,
        # 근거 탐색 (검증 전)
        "gold_evidence_coverage": _count(sum(bool(r["evidence_hit"]) for r in with_gold), len(with_gold)),
        "evidence_line_precision": _mean([sum(r["line_hits"]) / len(r["line_hits"]) for r in with_gold if r["line_hits"]]),
        "evidence_section_recall": _count(sum(any(s in r["gold_corrected"] for s in r["evidence_sections"]) for r in lab), len(lab)),
        "evidence_sections_per_doc": _mean([len(set(r["evidence_sections"])) for r in rows if r["evidence_sections"]]),
        # 화면 출처
        "source_section_recall_corrected": _count(sum(src_hit(r, "gold_corrected") for r in lab), len(lab)),
        "source_section_recall_strict": _count(sum(src_hit(r, "gold_strict") for r in strict), len(strict)),
        "source_section_precision": _mean([sum(s in r["gold_corrected"] for s in src_secs(r)) / len(src_secs(r))
                                           for r in lab_ans if r["sources"]]),
        "source_page_recall": _count(sum(r["status"] == ANSWERED and any(s[1] in r["gold_pages"] for s in r["sources"])
                                         for r in lab if r["gold_pages"]), sum(bool(r["gold_pages"]) for r in lab)),
        "sources_per_answer": _mean([len(r["sources"]) for r in answered]),
        "screen_correct_auto": _count(sum(src_hit(r, "gold_corrected") and bool(r["shown_evidence_hit"]) for r in lab), len(lab)),
        # 요청 항목 충족 (모델 신고 + 서버 재판정)
        "requirement_fill": _mean([sum(q["status"] == "FOUND" for q in r["requirements"]) / len(r["requirements"]) for r in reqs]),
        "answered_partial": sum(r["answer_scope"] == "PARTIAL" for r in answered),
        "scope_overclaim": sum(bool(r["verdict"].get("scope_overclaim")) for r in answered),
        # 검증
        "validation_pass_rate": _count(len(answered), len(judged)),
        "auto_unsupported_claim_docs": _count(sum(r["reason"] in SENTENCE_REASONS for r in summarised), len(summarised)),
        "labelled_answered_rate": _ratio(sum(r["status"] == ANSWERED for r in lab), len(lab)),
        "unlabelled_no_evidence_rate": _ratio(sum(r["status"] == NO_EVIDENCE for r in unlab), len(unlab)),
        "needs_human_labels": [*HUMAN_CRITERIA, "validator_verdict"],
        "latency_ms_per_document": {"p50": _pct(lat, .5), "p95": _pct(lat, .95), "max": _pct(lat, 1)},
        "latency_ms_per_top5": {"p50": _pct(top5_wall_ms, .5), "p95": _pct(top5_wall_ms, .95), "max": _pct(top5_wall_ms, 1)},
        "tokens": {"input_total": sum(tin), "output_total": sum(tout),
                   "input_mean": _ratio(sum(tin), len(tin)), "output_mean": _ratio(sum(tout), len(tout)),
                   "reported_calls": len(tin), "max_input": max(tin) if tin else None,
                   "max_output": max(tout) if tout else None,
                   # 로컬 Qwen(Ollama num_ctx 8192 − num_predict 512) 기준 입력이 잘릴 수 있는 문서 수. GPT에는 해당 없음(참고)
                   "near_local_context_limit": sum(t >= LOCAL_INPUT_LIMIT for t in tin)},
        "cost_usd": cost, "price_per_m": {"input": price_in_per_m, "output": price_out_per_m},
    }


UNREVIEWED = "UNREVIEWED"
REVIEW_VALUES = ("PASS", "FAIL", "NA")  # NA: 해당 없음 (예: 요약이 없는 문서)
# 사람 검토 기준 — 표현이 원문과 달라도 사실이 근거와 같으면 PASS. 근거에 없는 사실·다른 소제목 정보가 섞이면 FAIL
HUMAN_CRITERIA = ("groundedness", "relevance", "completeness", "identifier_accuracy", "source_consistency")
REVIEW_FIELDS = ["review_priority", "priority_reason", "action_item", "doc_key", "rank", "request_text",
                 # 자동 (시스템이 채움 — 사람 판정 아님)
                 "auto_status", "auto_reason", "auto_sources", "auto_evidence_sections", "auto_requirements", "auto_sentences",
                 "auto_evidence_text", "auto_summary", "auto_summary_shown", "auto_answer_scope", "auto_labelled",
                 "auto_gold_sections", "auto_evidence_hit",
                 # 사람 검토 (기본 UNREVIEWED, PASS/FAIL/NA)
                 *HUMAN_CRITERIA, "validator_verdict", "error_reason", "reviewer_note"]


def _sec(s) -> str:
    return HEADER_LABEL if s is None else s


def review_priority(r) -> tuple[int, str]:
    """검토 순서: P1 Gold 근거를 찾았는데 검증에서 막힌 Gold 쌍 → P2 나머지 Gold 쌍 → P3 화면 표시(라벨 없음)
    → P4 검증 차단(라벨 없음) → P5 근거 없음·사용 불가. 우선순위는 검토 순서일 뿐 판정이 아님."""
    if r["labelled"] and r["status"] == UNVERIFIED and r["evidence_hit"]:
        return 1, "REVIEW_REQUIRED: Gold 근거를 찾았는데 검증 차단 (정상 차단·오탐 확인)"
    if r["labelled"]:
        return 2, "Gold 라벨 쌍"
    if r["status"] == ANSWERED:
        return 3, "화면 표시 요약 (라벨 없음)"
    if r["status"] == UNVERIFIED:
        return 4, "검증 차단 (라벨 없음)"
    return 5, "근거 없음·사용 불가"


def review_rows(rows) -> list[dict]:
    """사람 검토표: **모든 문서**, 검토 우선순위 순(같은 순위 안에서는 원래 순서). 사람 칸은 UNREVIEWED (추정하지 않음)."""
    out = []
    for r in rows:
        prio, why = review_priority(r)
        out.append({
            "review_priority": f"P{prio}", "priority_reason": why,
            "action_item": f"{r['candidate_id']}#{r['item_no']}", "doc_key": r["doc_key"], "rank": r["rank"],
            "request_text": r["request_text"], "auto_status": r["status"], "auto_reason": r["reason"] or "",
            "auto_sources": " | ".join(f"{_sec(s)} p.{p}" for s, p in r["sources"]),
            "auto_evidence_sections": " | ".join(_sec(s) for s in dict.fromkeys(r["evidence_sections"])),
            "auto_requirements": " / ".join(f"[{q['status']}] {q['text']} L{q['lines']}" for q in r["requirements"]),
            "auto_sentences": " / ".join(f"{s['text']} ← {s['requirement_ids']} L{s['lines']}" for s in r["sentences"]),
            "auto_evidence_text": r["evidence_text"] or "",
            "auto_summary": r["summary"] or r.get("raw_summary") or "",
            "auto_summary_shown": "Y" if r["status"] == ANSWERED else "N",
            "auto_answer_scope": r.get("answer_scope") or "",
            "auto_labelled": "Y" if r["labelled"] else "N",
            "auto_gold_sections": " | ".join(_sec(s) for s in r["gold_corrected"]),
            "auto_evidence_hit": "" if r["evidence_hit"] is None else ("Y" if r["evidence_hit"] else "N"),
            **{c: UNREVIEWED for c in HUMAN_CRITERIA}, "validator_verdict": UNREVIEWED, "error_reason": "", "reviewer_note": ""})
    return sorted(out, key=lambda x: int(x["review_priority"][1:]))  # sorted는 안정 정렬


def write_review_csv(rows, path) -> int:
    data = review_rows(rows)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=REVIEW_FIELDS)
        w.writeheader()
        w.writerows(data)
    return len(data)


def review_metrics(reviewed: list[dict]) -> dict:
    """채운 검토표 → 기준별 PASS 비율. **PASS/FAIL로 채운 칸만** 분모 (UNREVIEWED·NA·빈 칸은 빠짐 — 추정하지 않음).
    화면에 보인 요약(auto_summary_shown=Y)과 검증에서 막힌 원출력을 나눠 셈. validator_verdict: 막힌 건이 옳은 차단(PASS)인가."""
    val = lambda r, k: (r.get(k) or "").strip().upper()
    shown = [r for r in reviewed if val(r, "auto_summary_shown") == "Y"]
    blocked = [r for r in reviewed if val(r, "auto_status") == UNVERIFIED]

    def score(group, k):
        done = [r for r in group if val(r, k) in ("PASS", "FAIL")]
        return {"pass": sum(val(r, k) == "PASS" for r in done), "reviewed": len(done), "rate": _ratio(sum(val(r, k) == "PASS" for r in done), len(done)),
                "unreviewed": sum(val(r, k) in ("", UNREVIEWED) for r in group)}

    all_ok = [r for r in shown if all(val(r, k) in ("PASS", "FAIL") for k in HUMAN_CRITERIA)]
    v = score(blocked, "validator_verdict")
    return {"shown_summaries": len(shown), "blocked_summaries": len(blocked),
            **{f"shown_{k}": score(shown, k) for k in HUMAN_CRITERIA},
            "shown_all_criteria_pass": {"pass": sum(all(val(r, k) == "PASS" for k in HUMAN_CRITERIA) for r in all_ok),
                                        "reviewed": len(all_ok)},
            "validator_correct_block": v["pass"], "validator_false_block": v["reviewed"] - v["pass"],
            "blocks_reviewed": v["reviewed"], "blocks_unreviewed": v["unreviewed"]}


COMPARABLE_KEYS = ("input_sha256", "prompt_version", "corpus_fingerprint", "schema")


def compare(a: dict, b: dict) -> dict:
    """두 실행 결과(같은 입력·프롬프트·코퍼스) 비교. 조건이 다르면 ValueError."""
    diff = [k for k in COMPARABLE_KEYS if a["meta"].get(k) != b["meta"].get(k)]
    if diff:
        raise ValueError(f"runs are not comparable (different {', '.join(diff)})")
    keys = [k for k in a["metrics"] if not isinstance(a["metrics"][k], (dict, list))]
    table = {k: (a["metrics"][k], b["metrics"].get(k)) for k in keys}
    pa = {(r["candidate_id"], r["item_no"], r["doc_key"]): r for r in a["rows"] if r["labelled"]}
    pb = {(r["candidate_id"], r["item_no"], r["doc_key"]): r for r in b["rows"] if r["labelled"]}
    both = sorted(set(pa) & set(pb))
    agree = sum(sorted(map(str, pa[k]["evidence_sections"])) == sorted(map(str, pb[k]["evidence_sections"])) for k in both)
    return {"a": a["meta"]["label"], "b": b["meta"]["label"], "metrics": table,
            "nested": {k: (a["metrics"][k], b["metrics"].get(k)) for k in a["metrics"] if isinstance(a["metrics"][k], dict)},
            "labelled_pairs_compared": len(both), "same_evidence_sections": agree}


def schema_fingerprint() -> str:
    """프롬프트·스키마·검증 상수의 해시 — 두 실행이 같은 계약을 썼는지 확인용."""
    from rag_service.document_focus import (MAX_EVIDENCE_LINES, MAX_SENTENCE, MAX_SENTENCES, MAX_SUMMARY, PROMPT_VERSION,
                                            REMINDER, SYSTEM_PROMPT, VALIDATOR_VERSION, focus_schema)
    shape = json.dumps(focus_schema(), sort_keys=True, ensure_ascii=False)
    consts = f"{MAX_SUMMARY}|{MAX_SENTENCE}|{MAX_SENTENCES}|{MAX_EVIDENCE_LINES}|{VALIDATOR_VERSION}"
    return hashlib.sha256(f"{PROMPT_VERSION}\n{SYSTEM_PROMPT}\n{REMINDER}\n{shape}\n{consts}".encode("utf-8")).hexdigest()[:16]
