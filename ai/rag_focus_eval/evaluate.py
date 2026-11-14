"""Document Focus 평가 핵심 — 운영 ``DocumentFocusService.run``을 그대로 호출하고 지표를 계산합니다 (DB·네트워크 없음).

공정 비교 조건 (``compare``가 확인): 같은 입력 파일 해시, 같은 프롬프트 버전, 같은 스키마, 같은 코퍼스 지문. 백엔드·모델만 다름.

라벨 (기존 Gold Set에서 옮긴 것만, 새로 만들지 않음): (Action Item, Top 5 문서) 43쌍의 정답 소제목(strict 34 / corrected 43)과
Gold 근거 인용문(43쌍 모두, ``data/focus_eval_gold_quotes_v1.json``).

자동 지표 (라벨 있음):
- ``evidence_localization``   모델이 고른 근거 줄이 Gold 근거 인용문과 20자 이상 연속 일치 (검증 전, 43쌍 분모)
- ``evidence_section_at1_corrected`` 근거 줄이 실제로 속한 소제목(서버 역매핑)이 corrected Gold 소제목 (검증 전)
- ``section_at1_corrected`` / ``_strict``  검증 통과(ANSWERED) + 소제목 출처가 Gold — **화면 기준 소제목 정답률**
- ``screen_correct_auto``     ANSWERED + 소제목 출처 정답 + 근거 일치 (요약 내용 정확성은 포함 안 됨 — 사람 검토 필요)
- ``validation_pass_rate``, ``reason_counts``  결정적 검증 통과율과 사유
- ``identifier_recall``       근거 줄 속 숫자·날짜·Lot·코드 중 요약에 남은 비율 (참고: 질문과 무관한 값도 분모에 있음)
- 지연 p50/p95/max (문서당, Top 5 한 화면), 토큰·비용(응답 usage × 실행자가 확인한 단가)

사람 검토가 필요한 지표 (라벨 없음 — 만들어서 계산하지 않음): Summary Groundedness, Summary Relevance, 검증기 오탐/정상 차단.
``review_rows``로 검토표를 만들고, 채운 표를 ``review_metrics``에 넣으면 계산합니다.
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

from rag_service.answer import NUMBER_OR_CODE
from rag_service.document_focus import ANSWERED, HEADER_LABEL, NO_EVIDENCE, UNVERIFIED, build_sections

PRE_CALL_REASONS = {"OUTSIDE_ACL", "DOCUMENT_VERSION_MISMATCH", "EXTERNAL_DOC_TRANSFER_BLOCKED", "PAGE_SOURCE_ERROR"}
EVIDENCE_MATCH_CHARS = 20  # Gold 인용문과 이 길이 이상(공백 무시) 연속으로 같으면 근거 일치. Gold가 더 짧으면 Gold 전체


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
    if not e:
        return False
    for q in gold_quotes:
        g = _squash(q)
        need = min(EVIDENCE_MATCH_CHARS, len(g))
        m = difflib.SequenceMatcher(None, g, e, autojunk=False).find_longest_match(0, len(g), 0, len(e))
        if need and m.size >= need:
            return True
    return False


def _section_of(f) -> tuple[bool, str | None]:
    """(근거가 소제목에 매핑됐는가, 그 소제목 경로; 머리말은 None). v2에서는 서버가 근거 위치로 정한 소제목."""
    label = (f.meta or {}).get("section_label")
    if label is None:
        return False, None
    return True, None if label == HEADER_LABEL else label


def gold_quote_key(candidate_id, item_no, doc_key) -> str:
    return f"{candidate_id}#{item_no}#{doc_key}"


def run_eval(items, service, chunks, page_source, *, limit=None, budget=None, on_item=None, gold_quotes=None) -> dict:
    """items(고정 입력)마다 Top 5를 DocRef로 풀어 ``service.run`` 1회 (문서당 독립 호출). 결과 행 + 화면당 wall time.

    ``budget(rows) -> bool``이 False를 돌려주면 다음 항목부터 멈춥니다 (비용 상한). ``gold_quotes``: {gold_quote_key: [인용문]}."""
    docs = documents_by_key(chunks)
    gold_quotes = gold_quotes or {}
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
            mapped, section = _section_of(f)
            meta = f.meta or {}
            gq = gold_quotes.get(gold_quote_key(item["candidate_id"], item.get("item_no"), key)) if lab else None
            rows.append({
                "candidate_id": item["candidate_id"], "item_no": item.get("item_no"), "rank": rank, "doc_key": key,
                "request_text": item["request_text"], "n_sections": len(build_sections(chunks, hit.document)),
                "n_lines": meta.get("n_lines"),
                "labelled": lab is not None, "gold_strict": lab["strict"] if lab else [],
                "gold_corrected": lab["corrected"] if lab else [],
                "status": f.status, "reason": f.reason, "evidence_mapped": mapped, "evidence_section": section,
                "section_path": f.section_path, "page": f.page, "summary": f.summary,
                "evidence_lines": meta.get("evidence_lines"), "evidence_text": meta.get("evidence_text"),
                "evidence_hit": evidence_hit(meta.get("evidence_text"), gq) if lab else None,
                "model": f.model, "input_tokens": f.input_tokens, "output_tokens": f.output_tokens, "latency_ms": f.latency_ms,
                "called": f.reason not in PRE_CALL_REASONS,
                # 검증 실패 분석용 모델 원출력 (결과 파일은 /storage 아래, 커밋 안 함)
                "raw_summary": meta.get("raw_summary"), "raw_evidence_lines": meta.get("raw_evidence_lines"),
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


def _ids(text):
    return set(NUMBER_OR_CODE.findall(text or ""))


def metrics(rows, top5_wall_ms, *, price_in_per_m=None, price_out_per_m=None) -> dict:
    lab = [r for r in rows if r["labelled"]]
    strict = [r for r in lab if r["gold_strict"]]
    unlab = [r for r in rows if not r["labelled"]]
    called = [r for r in rows if r["called"]]
    answered = [r for r in rows if r["status"] == ANSWERED]
    judged = [r for r in rows if r["status"] in (ANSWERED, UNVERIFIED)]
    with_gold = [r for r in lab if r["evidence_hit"] is not None]

    def sec_ok(r, key, need_answered=True):
        if need_answered and r["status"] != ANSWERED:
            return False
        return r["evidence_mapped"] and r["evidence_section"] in r[key]

    id_recall = []
    for r in answered:
        e, s = _ids(r["evidence_text"]), _ids(r["summary"])
        if e:
            id_recall.append(len(e & s) / len(e))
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
    return {
        "items": len(top5_wall_ms), "documents": len(rows), "called": len(called), "labelled_pairs": len(lab),
        "strict_pairs": len(strict), "gold_quote_pairs": len(with_gold),
        "status_counts": statuses, "reason_counts": reasons,
        "evidence_localization": _ratio(sum(bool(r["evidence_hit"]) for r in with_gold), len(with_gold)),
        "evidence_section_at1_corrected": _ratio(sum(sec_ok(r, "gold_corrected", False) for r in lab), len(lab)),
        "section_at1_corrected": _ratio(sum(sec_ok(r, "gold_corrected") for r in lab), len(lab)),
        "section_at1_strict": _ratio(sum(sec_ok(r, "gold_strict") for r in strict), len(strict)),
        "screen_correct_auto": _ratio(sum(sec_ok(r, "gold_corrected") and bool(r["evidence_hit"]) for r in lab), len(lab)),
        "labelled_answered_rate": _ratio(sum(r["status"] == ANSWERED for r in lab), len(lab)),
        "unlabelled_no_evidence_rate": _ratio(sum(r["status"] == NO_EVIDENCE for r in unlab), len(unlab)),
        "validation_pass_rate": _ratio(len(answered), len(judged)),
        "identifier_recall": _ratio(sum(id_recall), len(id_recall)),
        "needs_human_labels": ["summary_groundedness", "summary_relevance", "validator_false_block", "validator_correct_block"],
        "latency_ms_per_document": {"p50": _pct(lat, .5), "p95": _pct(lat, .95), "max": _pct(lat, 1)},
        "latency_ms_per_top5": {"p50": _pct(top5_wall_ms, .5), "p95": _pct(top5_wall_ms, .95), "max": _pct(top5_wall_ms, 1)},
        "tokens": {"input_total": sum(tin), "output_total": sum(tout),
                   "input_mean": _ratio(sum(tin), len(tin)), "output_mean": _ratio(sum(tout), len(tout)),
                   "reported_calls": len(tin)},
        "cost_usd": cost, "price_per_m": {"input": price_in_per_m, "output": price_out_per_m},
    }


REVIEW_FIELDS = ["candidate_id", "item_no", "doc_key", "request_text", "status", "reason", "evidence_section", "evidence_text",
                 "summary_shown_or_raw", "grounded(Y/N)", "relevant(Y/N)", "block_correct(Y/N)", "note"]


def review_rows(rows) -> list[dict]:
    """사람 검토표: 요약을 낸 문서(ANSWERED·UNVERIFIED). 빈 칸(grounded·relevant·block_correct)을 검토자가 채움."""
    out = []
    for r in rows:
        if r["status"] not in (ANSWERED, UNVERIFIED):
            continue
        out.append({"candidate_id": r["candidate_id"], "item_no": r["item_no"], "doc_key": r["doc_key"],
                    "request_text": r["request_text"], "status": r["status"], "reason": r["reason"] or "",
                    "evidence_section": r["evidence_section"] or (HEADER_LABEL if r["evidence_mapped"] else ""),
                    "evidence_text": r["evidence_text"] or "", "summary_shown_or_raw": r["summary"] or r["raw_summary"] or "",
                    "grounded(Y/N)": "", "relevant(Y/N)": "", "block_correct(Y/N)": "", "note": ""})
    return out


def write_review_csv(rows, path) -> int:
    data = review_rows(rows)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=REVIEW_FIELDS)
        w.writeheader()
        w.writerows(data)
    return len(data)


def review_metrics(reviewed: list[dict]) -> dict:
    """채운 검토표 → Groundedness·Relevance(ANSWERED 기준), 검증기 오탐·정상 차단(UNVERIFIED 기준). 빈 칸은 미검토로 셈."""
    yes = lambda v: (v or "").strip().upper() == "Y"
    filled = lambda v: (v or "").strip().upper() in ("Y", "N")
    ans = [r for r in reviewed if r["status"] == ANSWERED]
    unv = [r for r in reviewed if r["status"] == UNVERIFIED]
    g = [r for r in ans if filled(r["grounded(Y/N)"])]
    rel = [r for r in ans if filled(r["relevant(Y/N)"])]
    b = [r for r in unv if filled(r["block_correct(Y/N)"])]
    return {"summary_groundedness": _ratio(sum(yes(r["grounded(Y/N)"]) for r in g), len(g)), "groundedness_reviewed": len(g),
            "summary_relevance": _ratio(sum(yes(r["relevant(Y/N)"]) for r in rel), len(rel)), "relevance_reviewed": len(rel),
            "validator_correct_block": sum(yes(r["block_correct(Y/N)"]) for r in b),
            "validator_false_block": sum(not yes(r["block_correct(Y/N)"]) for r in b), "blocks_reviewed": len(b),
            "answered_total": len(ans), "unverified_total": len(unv)}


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
    agree = sum(pa[k]["evidence_section"] == pb[k]["evidence_section"] and pa[k]["evidence_mapped"] == pb[k]["evidence_mapped"]
                for k in both)
    return {"a": a["meta"]["label"], "b": b["meta"]["label"], "metrics": table,
            "nested": {k: (a["metrics"][k], b["metrics"].get(k)) for k in a["metrics"] if isinstance(a["metrics"][k], dict)},
            "labelled_pairs_compared": len(both), "same_evidence_section": agree}


def schema_fingerprint() -> str:
    """프롬프트·스키마·검증 상수의 해시 — 두 실행이 같은 계약을 썼는지 확인용."""
    from rag_service.document_focus import MAX_EVIDENCE_LINES, MAX_SUMMARY, PROMPT_VERSION, SYSTEM_PROMPT, focus_schema
    shape = json.dumps(focus_schema(), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(f"{PROMPT_VERSION}\n{SYSTEM_PROMPT}\n{shape}\n{MAX_SUMMARY}\n{MAX_EVIDENCE_LINES}".encode("utf-8")).hexdigest()[:16]
