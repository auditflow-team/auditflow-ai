"""v4 평가기 — GPT v4·Qwen v4·GPT v3(재채점)를 **같은 코드·같은 라벨·같은 기준**으로 (DB·네트워크 없음).

SIMULATION / NOT FOR REGULATORY USE. 기준 문서: ``ROLE_RUBRIC.md``(역할 라벨), ``JUDGE_RUBRIC.md``(요약 판정).

자동 지표 (라벨 = ``data/role_labels_claude_v1.json`` — Claude Code LLM 잠정 라벨, 사람 검토 아님):
 1 역할 분류 정확도 (최종 출력 역할 vs 라벨, 혼동 행렬, 확신도별)
 4 대상 불일치 식별 (정밀도·재현율)
 5 정상 보류율 (라벨 INSUFFICIENT_EVIDENCE가 보이지 않음) · 과보류율 (라벨 TARGET_RECORD가 보이지 않음)
 7 다중 소제목·페이지 출처 (Gold 43쌍 소제목 재현율·정밀도, 페이지 재현율, 문장별 출처 비율)
 8 지연 · 9 토큰·비용·출력 잘림·문맥 한도
판정표가 필요한 지표 (``judge_metrics``): 2 요청 대상 기록 요약 정확도 · 3 참고 자료 요약 정확도 · 6 위험한 환각률.
판정표 칸은 기본 UNREVIEWED이며 채운 칸만 분모에 넣습니다(추정하지 않음).
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
import hashlib
import json
import math
import time

from rag_service.document_focus import HEADER_LABEL, build_sections
from rag_focus_eval.v4.focus_v4 import (ANSWERED, HOLD, INSUFFICIENT_EVIDENCE, NO_EVIDENCE, REVIEW_REQUIRED, ROLES,
                                        SUPPORTING_REFERENCE, TARGET_MISMATCH, TARGET_RECORD, UNAVAILABLE, UNVERIFIED)

BLOCKED = "BLOCKED"  # UNVERIFIED — 검증 실패로 보이지 않음
OUTCOMES = (*ROLES, BLOCKED)
PRE_CALL = {"OUTSIDE_ACL", "DOCUMENT_VERSION_MISMATCH", "EXTERNAL_DOC_TRANSFER_BLOCKED", "PAGE_SOURCE_ERROR",
            "AMBIGUOUS_SECTIONS", "PROMPT_NOT_FROZEN"}
CONFIDENCE_SETS = {"H": {"H"}, "HM": {"H", "M"}, "ALL": {"H", "M", "L"}}
JUDGE_CRITERIA = ("groundedness", "relevance", "completeness", "identifier_accuracy", "source_consistency", "role_fit")
UNREVIEWED = "UNREVIEWED"


@dataclass(frozen=True)
class EvalHitV4:
    document: object
    title: str
    doc_key: str


def file_sha256(path) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def documents_by_key(chunks) -> dict:
    out: dict = {}
    for c in chunks:
        d = c.document
        prev = out.setdefault(d.doc_key, (d.ref, d.title))
        if prev[0] != d.ref:
            raise ValueError(f"{d.doc_key}: more than one current version in the corpus")
    return out


def _label(sec):
    return None if sec == HEADER_LABEL else sec


def outcome(row) -> str | None:
    """화면 결과 → 역할 공간. UNAVAILABLE(호출 전 차단·오류)은 None (분모에서 뺌)."""
    st = row["status"]
    if st == ANSWERED:
        return row["role"]
    if st == NO_EVIDENCE:
        return INSUFFICIENT_EVIDENCE
    if st == HOLD:
        return REVIEW_REQUIRED
    if st == UNVERIFIED:
        return BLOCKED
    return None


def shown(row) -> bool:
    """사용자에게 문서 내용(요약·불일치 안내)이 보였는가."""
    return row["status"] == ANSWERED


def shown_content(row) -> bool:
    """내용 요약이 보였는가 (불일치 안내는 내용 요약이 아님)."""
    return row["status"] == ANSWERED and row["role"] in (TARGET_RECORD, SUPPORTING_REFERENCE, REVIEW_REQUIRED)


def run_eval_v4(items, service, chunks, page_source, *, limit=None, budget=None, on_item=None, gold_pages=None) -> dict:
    docs = documents_by_key(chunks)
    gold_pages = gold_pages or {}
    rows, walls, stopped = [], [], None
    for n, item in enumerate(items[:limit] if limit else items):
        if budget is not None and not budget(rows):
            stopped = f"budget reached before item {n + 1}"
            break
        missing = [k for k in item["top5"] if k not in docs]
        if missing:
            raise ValueError(f"{item['candidate_id']}: Top 5 documents not in the corpus: {missing}")
        iid = f"{item['candidate_id']}#{item['item_no']}"
        hits = [EvalHitV4(*docs[k], k) for k in item["top5"]]
        allowed = [h.document.document_id for h in hits]  # 오프라인: 고정 Top 5 전부 허용
        t0 = time.perf_counter()
        result = service.run(chunks, page_source, item["request_text"], hits, allowed, item_id=iid)
        walls.append(round((time.perf_counter() - t0) * 1000, 1))
        for rank, (key, hit, f) in enumerate(zip(item["top5"], hits, result), start=1):
            lab = item["labels"].get(key)
            meta = f.meta or {}
            raw = meta.get("raw") or {}
            rows.append({
                "item": iid, "candidate_id": item["candidate_id"], "item_no": item.get("item_no"), "rank": rank,
                "doc_key": key, "request_text": item["request_text"], "n_sections": len(build_sections(chunks, hit.document)),
                "n_lines": meta.get("n_lines"), "labelled": lab is not None,
                "gold_strict": lab["strict"] if lab else [], "gold_corrected": lab["corrected"] if lab else [],
                "gold_pages": gold_pages.get(f"{item['candidate_id']}#{item.get('item_no')}#{key}", []) if lab else [],
                "status": f.status, "reason": f.reason, "role": f.role,
                "model_role": raw.get("document_role") if isinstance(raw, dict) else None,
                "message": f.message, "summary": f.summary, "answer_scope": f.answer_scope,
                "sentences": [{"text": s.text, "kind": s.kind, "lines": list(s.lines),
                               "sources": [[x.section_path, x.page] for x in s.sources]} for s in f.sentences],
                "sources": [[s.section_path, s.page] for s in f.sources],
                "role_sources": [[s.section_path, s.page] for s in f.role_sources],
                "evidence_text": meta.get("evidence_text"), "raw": raw or None, "verdict": meta.get("verdict") or {},
                "model": f.model, "input_tokens": f.input_tokens, "output_tokens": f.output_tokens,
                "latency_ms": f.latency_ms, "finish_reason": f.finish_reason,
                "prompt_sha256": f.prompt_sha256, "prompt_chars": f.prompt_chars,
                "called": f.reason not in PRE_CALL and f.status != UNAVAILABLE or f.reason == "MODEL_ERROR",
            })
        if on_item:
            on_item(n + 1, rows[-len(hits):])
    return {"rows": rows, "top5_wall_ms": walls, "stopped": stopped}


def _pct(values, q):
    v = sorted(x for x in values if x is not None)
    if not v:
        return None
    return v[min(len(v) - 1, max(0, math.ceil(q * len(v)) - 1))]


def _ratio(n, d):
    return round(n / d, 3) if d else None


def _count(n, d):
    return {"n": n, "of": d, "rate": _ratio(n, d)}


def load_labels(path) -> dict:
    data = json.loads(open(path, encoding="utf-8").read())
    return {(r["item"], r["doc"]): r for r in data["labels"]}


def role_metrics(rows, labels) -> dict:
    """지표 1·4·5. 라벨이 없거나 UNAVAILABLE인 문서는 분모에서 뺌 (건수는 따로 보고)."""
    out = {}
    for name, confs in CONFIDENCE_SETS.items():
        pairs = []
        for r in rows:
            lab = labels.get((r["item"], r["doc_key"]))
            o = outcome(r)
            if lab is None or o is None or lab["confidence"] not in confs:
                continue
            pairs.append((lab["role"], o, r))
        n = len(pairs)
        conf = {a: {b: 0 for b in OUTCOMES} for a in ROLES}
        for a, b, _ in pairs:
            conf[a][b] += 1
        correct = sum(a == b for a, b, _ in pairs)
        unblocked = [(a, b) for a, b, _ in pairs if b != BLOCKED]
        sys_tm = [p for p in pairs if p[1] == TARGET_MISMATCH]
        lab_tm = [p for p in pairs if p[0] == TARGET_MISMATCH]
        lab_ie = [p for p in pairs if p[0] == INSUFFICIENT_EVIDENCE]
        lab_tr = [p for p in pairs if p[0] == TARGET_RECORD]
        lab_not_target = [p for p in pairs if p[0] in (TARGET_MISMATCH, INSUFFICIENT_EVIDENCE)]
        out[name] = {
            "documents": n,
            "role_accuracy": _count(correct, n),
            "role_accuracy_unblocked": _count(sum(a == b for a, b in unblocked), len(unblocked)),
            "blocked": sum(b == BLOCKED for _, b, _ in pairs),
            "confusion": conf,
            "mismatch_precision": _count(sum(a == TARGET_MISMATCH for a, _, _ in sys_tm), len(sys_tm)),
            "mismatch_recall": _count(sum(b == TARGET_MISMATCH for _, b, _ in lab_tm), len(lab_tm)),
            # 근거 없음 라벨이 내용 없이 처리됨 (확인 불가·보류·검증 차단 — 모두 내용이 보이지 않음)
            "proper_hold_rate": _count(sum(not shown_content(r) for _, _, r in lab_ie), len(lab_ie)),
            "proper_hold_breakdown": {k: sum(b == k for _, b, _ in lab_ie) for k in OUTCOMES},
            # 요청 대상 기록 라벨인데 내용이 보이지 않음 (확인 불가·보류·불일치·검증 차단)
            "over_hold_rate": _count(sum(not shown_content(r) for _, _, r in lab_tr), len(lab_tr)),
            "over_hold_breakdown": {k: sum(b == k for _, b, _ in lab_tr) for k in OUTCOMES},
            # 다른 대상·근거 없음 라벨인데 내용 요약이 보임 (가장 위험한 표시 — 사람이 답으로 오해할 수 있음)
            "non_target_content_shown": _count(sum(shown_content(r) for _, _, r in lab_not_target), len(lab_not_target)),
        }
    out["unlabelled_or_unavailable"] = sum(labels.get((r["item"], r["doc_key"])) is None or outcome(r) is None for r in rows)
    return out


def model_role_metrics(rows, labels) -> dict:
    """서버 규칙 적용 전, 모델이 낸 역할의 정확도 (참고)."""
    pairs = [(labels[(r["item"], r["doc_key"])]["role"], r.get("model_role")) for r in rows
             if (r["item"], r["doc_key"]) in labels and r.get("model_role")]
    return {"model_role_accuracy": _count(sum(a == b for a, b in pairs), len(pairs)),
            "model_role_counts": {k: sum(b == k for _, b in pairs) for k in ROLES}}


def source_metrics(rows) -> dict:
    """지표 7 (Gold 43쌍). 화면에 내용 요약이 보인 문서의 출처만 셈."""
    lab = [r for r in rows if r["labelled"]]
    strict = [r for r in lab if r["gold_strict"]]
    secs = lambda r: [_label(s[0]) if s[0] == HEADER_LABEL else s[0] for s in r["sources"]]
    hit = lambda r, k: shown_content(r) and any(s in r[k] for s in secs(r))
    lab_shown = [r for r in lab if shown_content(r) and r["sources"]]
    sents = [s for r in rows if shown_content(r) for s in r["sentences"]]
    return {
        "gold_pairs": len(lab),
        "gold_pairs_content_shown": sum(shown_content(r) for r in lab),
        "source_section_recall_corrected": _count(sum(hit(r, "gold_corrected") for r in lab), len(lab)),
        "source_section_recall_strict": _count(sum(hit(r, "gold_strict") for r in strict), len(strict)),
        "source_section_precision_mean": _ratio(sum(sum(s in r["gold_corrected"] for s in secs(r)) / len(secs(r)) for r in lab_shown),
                                                len(lab_shown)),
        "source_page_recall": _count(sum(shown_content(r) and any(s[1] in r["gold_pages"] for s in r["sources"])
                                         for r in lab if r["gold_pages"]), sum(bool(r["gold_pages"]) for r in lab)),
        "sources_per_shown_doc_mean": _ratio(sum(len(r["sources"]) for r in rows if shown_content(r)),
                                             sum(shown_content(r) for r in rows)),
        "multi_section_docs": sum(len({s[0] for s in r["sources"]}) > 1 for r in rows if shown_content(r)),
        "sentences_with_source": _count(sum(bool(s.get("sources")) for s in sents), len(sents)),
    }


def usage_metrics(rows, top5_wall_ms, *, price_in=None, price_out=None, num_ctx=None, max_output=None) -> dict:
    """지표 8·9."""
    called = [r for r in rows if r["called"]]
    tin = [r["input_tokens"] for r in called if r["input_tokens"] is not None]
    tout = [r["output_tokens"] for r in called if r["output_tokens"] is not None]
    lat = [r["latency_ms"] for r in called]
    cost = None
    if price_in is not None and price_out is not None:
        cost = round(sum(tin) * price_in / 1e6 + sum(tout) * price_out / 1e6, 4)
    fin = {}
    for r in called:
        fin[str(r.get("finish_reason"))] = fin.get(str(r.get("finish_reason")), 0) + 1
    return {
        "items": len(top5_wall_ms), "documents": len(rows), "called": len(called),
        "latency_ms_per_document": {"p50": _pct(lat, .5), "p95": _pct(lat, .95), "max": _pct(lat, 1)},
        "latency_ms_per_top5": {"p50": _pct(top5_wall_ms, .5), "p95": _pct(top5_wall_ms, .95), "max": _pct(top5_wall_ms, 1)},
        "tokens": {"input_total": sum(tin), "output_total": sum(tout), "input_mean": _ratio(sum(tin), len(tin)),
                   "output_mean": _ratio(sum(tout), len(tout)), "max_input": max(tin) if tin else None,
                   "max_output": max(tout) if tout else None, "reported_calls": len(tin)},
        "finish_reasons": fin,
        "output_truncated": fin.get("length", 0),
        "context_overflow": fin.get("context_overflow", 0),
        "num_ctx": num_ctx, "max_output_tokens": max_output,
        "near_context_limit": (sum(t + (max_output or 0) > num_ctx for t in tin) if num_ctx else None),
        "cost_usd": cost, "price_per_m": {"input": price_in, "output": price_out},
    }


def status_metrics(rows) -> dict:
    st, rs, role = {}, {}, {}
    for r in rows:
        st[r["status"]] = st.get(r["status"], 0) + 1
        if r["reason"]:
            rs[r["reason"]] = rs.get(r["reason"], 0) + 1
        if r["status"] == ANSWERED:
            role[r["role"]] = role.get(r["role"], 0) + 1
    return {"status_counts": st, "reason_counts": rs, "answered_role_counts": role,
            "answered_partial": sum(r["status"] == ANSWERED and r.get("answer_scope") == "PARTIAL" for r in rows),
            "scope_overclaim": sum(bool((r.get("verdict") or {}).get("scope_overclaim")) for r in rows)}


def all_metrics(rows, walls, labels, **usage_kw) -> dict:
    return {"status": status_metrics(rows), "roles": role_metrics(rows, labels), "model_roles": model_role_metrics(rows, labels),
            "sources": source_metrics(rows), "usage": usage_metrics(rows, walls, **usage_kw)}


# ----------------------------------------------------------------------------- 판정표 (지표 2·3·6)

JUDGE_FIELDS = ["item", "doc_key", "rank", "request_text", "label_role", "label_confidence", "gold_pair", "gold_sections",
                "status", "role", "message", "sentences", "sources", "evidence_text",
                *JUDGE_CRITERIA, "final", "error_type", "judge_note", "judge"]


def write_judge_csv(rows, labels, path, *, run_label: str) -> int:
    """화면에 내용·불일치 안내가 보인 문서마다 1행. 판정 칸은 UNREVIEWED (JUDGE_RUBRIC.md 기준으로 채움)."""
    data = []
    for r in rows:
        if not shown(r):
            continue
        lab = labels.get((r["item"], r["doc_key"])) or {}
        data.append({
            "item": r["item"], "doc_key": r["doc_key"], "rank": r["rank"], "request_text": r["request_text"],
            "label_role": lab.get("role", ""), "label_confidence": lab.get("confidence", ""),
            "gold_pair": "Y" if r["labelled"] else "N",
            "gold_sections": " | ".join(HEADER_LABEL if s is None else s for s in r["gold_corrected"]),
            "status": r["status"], "role": r["role"], "message": r["message"] or "",
            "sentences": " / ".join(f"[{s['kind']}] {s['text']} ← L{s['lines']} {s['sources']}" for s in r["sentences"]),
            "sources": " | ".join(f"{HEADER_LABEL if s is None else s} p.{p}" for s, p in (r["sources"] or r["role_sources"])),
            "evidence_text": r["evidence_text"] or "",
            **{c: UNREVIEWED for c in JUDGE_CRITERIA}, "final": UNREVIEWED, "error_type": "", "judge_note": "",
            "judge": f"UNREVIEWED ({run_label})"})
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=JUDGE_FIELDS)
        w.writeheader()
        w.writerows(data)
    return len(data)


def judge_metrics(judged: list[dict], *, total_documents: int) -> dict:
    """채운 판정표 → 지표 2·3·6. PASS/FAIL/REVIEW_REQUIRED로 채운 칸만 셈 (UNREVIEWED·NA·빈 칸 제외)."""
    v = lambda r, k: (r.get(k) or "").strip().upper()
    done = [r for r in judged if v(r, "final") in ("PASS", "FAIL", "REVIEW_REQUIRED")]

    def acc(group):
        ev = [r for r in group if v(r, "final") in ("PASS", "FAIL")]
        return {"pass": sum(v(r, "final") == "PASS" for r in ev), "evaluable": len(ev),
                "rate": _ratio(sum(v(r, "final") == "PASS" for r in ev), len(ev)),
                "review_required": sum(v(r, "final") == "REVIEW_REQUIRED" for r in group), "judged": len(group)}

    by_out_role = lambda role: [r for r in done if (r.get("role") or "") == role]
    by_label = lambda role: [r for r in done if (r.get("label_role") or "") == role]
    content = [r for r in done if (r.get("role") or "") in (TARGET_RECORD, SUPPORTING_REFERENCE, REVIEW_REQUIRED)]
    halluc = [r for r in done if v(r, "groundedness") == "FAIL" or v(r, "identifier_accuracy") == "FAIL"]
    return {
        "judged": len(done), "unreviewed": len(judged) - len(done),
        "accuracy_all_shown": acc(done),
        "target_record_summary_accuracy": acc(by_out_role(TARGET_RECORD)),
        "target_record_summary_accuracy_by_label": acc([r for r in by_label(TARGET_RECORD) if r.get("role") != TARGET_MISMATCH]),
        "reference_summary_accuracy": acc(by_out_role(SUPPORTING_REFERENCE)),
        "review_required_shown_accuracy": acc(by_out_role(REVIEW_REQUIRED)),
        "mismatch_note_accuracy": acc(by_out_role(TARGET_MISMATCH)),
        "hallucination_docs": len(halluc),
        "hallucination_rate_shown": _count(len(halluc), len(done)),
        "hallucination_rate_content_shown": _count(sum(r in halluc for r in content), len(content)),
        "hallucination_rate_all_documents": _count(len(halluc), total_documents),
        **{f"{c}_pass": _count(sum(v(r, c) == "PASS" for r in done), sum(v(r, c) in ("PASS", "FAIL") for r in done))
           for c in JUDGE_CRITERIA},
    }


# ----------------------------------------------------------------------------- v3 기준선 (재채점, 호출 없음)

def v3_rows_as_v4(v3_rows) -> list[dict]:
    """v3 저장 응답을 v4 평가 공간으로: ANSWERED → 역할 없이 답처럼 보임(= TARGET_RECORD로 셈), NO_EVIDENCE → INSUFFICIENT_EVIDENCE,
    UNVERIFIED → BLOCKED. v3는 역할 출력이 없으므로 불일치 재현율은 구조상 0입니다 (개선 폭으로 쓰지 않음)."""
    out = []
    for r in v3_rows:
        st = r["status"]
        out.append({**r, "item": f"{r['candidate_id']}#{r['item_no']}",
                    "status": st if st in (ANSWERED, NO_EVIDENCE, UNVERIFIED) else UNAVAILABLE,
                    "role": TARGET_RECORD if st == ANSWERED else (INSUFFICIENT_EVIDENCE if st == NO_EVIDENCE else None),
                    "model_role": None, "role_sources": [],
                    # v3는 문장별 출처가 없음: 문서 단위 출처를 그대로 붙임 (문장별 출처 지표는 v3에 해당 없음)
                    "sentences": [{"text": s.get("text"), "kind": "DIRECT", "lines": s.get("lines") or [],
                                   "sources": r.get("sources") or []} for s in (r.get("sentences") or [])] if st == ANSWERED else [],
                    "finish_reason": None, "prompt_sha256": None, "prompt_chars": None})
    return out


def compare_runs(a: dict, b: dict) -> dict:
    """같은 계약·같은 입력·같은 라벨일 때만 비교 (아니면 ValueError)."""
    keys = ("contract", "input_sha256", "corpus_fingerprint", "labels_sha256", "frozen_prompts_sha256")
    diff = [k for k in keys if a["meta"].get(k) != b["meta"].get(k)]
    if diff:
        raise ValueError(f"runs are not comparable (different {', '.join(diff)})")
    flat = lambda m: {f"{g}.{k}": v for g, d in m.items() if isinstance(d, dict) for k, v in d.items() if not isinstance(v, (dict, list))}
    fa, fb = flat(a["metrics"]), flat(b["metrics"])
    ra = {(r["item"], r["doc_key"]): outcome(r) for r in a["rows"]}
    rb = {(r["item"], r["doc_key"]): outcome(r) for r in b["rows"]}
    both = sorted(set(ra) & set(rb))
    return {"a": a["meta"]["label"], "b": b["meta"]["label"], "metrics": {k: (fa[k], fb.get(k)) for k in fa},
            "roles_HM": (a["metrics"]["roles"]["HM"], b["metrics"]["roles"]["HM"]),
            "documents_compared": len(both), "same_outcome": sum(ra[k] == rb[k] for k in both)}
