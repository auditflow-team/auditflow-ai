"""Document Focus 평가 핵심 — 운영 ``DocumentFocusService.run``을 그대로 호출하고 지표를 계산합니다 (DB·네트워크 없음).

공정 비교 조건 (``compare``가 확인): 같은 입력 파일 해시, 같은 프롬프트 버전, 같은 코퍼스 지문. 백엔드·모델만 다름.

지표 (라벨 = Gold 근거가 있는 (Action Item, Top 5 문서) 쌍, 38건 중 43쌍 — G088은 Action Item 2건):
- ``section_at1_corrected``  검증 통과(ANSWERED) + 고른 소제목이 corrected Gold 소제목 → 화면에 보인 요약이 정답 소제목
- ``section_at1_strict``     같은 기준, strict Gold가 있는 쌍만
- ``selection_at1_corrected`` 검증 전 모델의 선택만 (UNVERIFIED여도 고른 소제목이 맞으면 정답) — 선택 능력과 검증 손실 분리
- ``labelled_answered_rate``  라벨 쌍 중 ANSWERED 비율 (정답 문서인데 요약을 못 보여 준 비율의 반대)
- ``unlabelled_no_evidence_rate`` 라벨 없는 문서 중 NO_EVIDENCE 비율 (참고: 라벨 없음 ≠ 답 없음)
- ``validation_pass_rate``   ANSWERED / (ANSWERED + UNVERIFIED) — 모델이 낸 요약 중 결정적 검증 통과 비율
- ``identifier_recall``       인용 속 숫자·날짜·Lot·코드 중 요약에 그대로 남은 비율 (ANSWERED 평균)
- ``summary_ids_in_quote``    요약 속 숫자·코드가 인용에도 있는 비율 (검증은 소제목 원문 기준이라 1.0 미만일 수 있음)
- 지연: 문서당(호출된 문서) p50/p95/max, Top 5 한 화면(wall) p50/p95/max
- 토큰·비용: 실제 응답 usage만 합산. 단가를 주면 비용 계산 (단가는 실행자가 확인해 입력 — 코드에 고정하지 않음)
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import time

from rag_service.answer import NUMBER_OR_CODE
from rag_service.document_focus import ANSWERED, HEADER_LABEL, NO_EVIDENCE, UNVERIFIED, build_sections

PRE_CALL_REASONS = {"OUTSIDE_ACL", "DOCUMENT_VERSION_MISMATCH", "EXTERNAL_DOC_TRANSFER_BLOCKED", "PAGE_SOURCE_ERROR"}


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


def _chosen(f) -> tuple[bool, str | None]:
    """(모델이 소제목을 골랐는가, 고른 소제목 경로; 머리말은 None)."""
    label = (f.meta or {}).get("section_label")
    if label is None:
        return False, None
    return True, None if label == HEADER_LABEL else label


def run_eval(items, service, chunks, page_source, *, limit=None, budget=None, on_item=None) -> dict:
    """items(고정 입력)마다 Top 5를 DocRef로 풀어 ``service.run`` 1회 (문서당 독립 호출). 결과 행 + 화면당 wall time.

    ``budget(rows) -> bool``이 False를 돌려주면 다음 항목부터 멈춥니다 (비용 상한)."""
    docs = documents_by_key(chunks)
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
            chose, chosen = _chosen(f)
            rows.append({
                "candidate_id": item["candidate_id"], "item_no": item.get("item_no"), "rank": rank, "doc_key": key, "n_sections": len(build_sections(chunks, hit.document)),
                "labelled": lab is not None, "gold_strict": lab["strict"] if lab else [],
                "gold_corrected": lab["corrected"] if lab else [],
                "status": f.status, "reason": f.reason, "chose_section": chose, "chosen_section": chosen,
                "section_path": f.section_path, "page": f.page, "summary": f.summary, "evidence_quote": f.evidence_quote,
                "model": f.model, "input_tokens": f.input_tokens, "output_tokens": f.output_tokens, "latency_ms": f.latency_ms,
                "called": f.reason not in PRE_CALL_REASONS,
                # 검증 실패 분석용 모델 원출력 (결과 파일은 /storage 아래, 커밋 안 함)
                "raw_summary": (f.meta or {}).get("raw_summary"), "raw_quote": (f.meta or {}).get("raw_quote"),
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

    def hit(r, key, need_answered=True):
        if need_answered and r["status"] != ANSWERED:
            return False
        return r["chose_section"] and r["chosen_section"] in r[key]

    id_recall, ids_in_quote = [], []
    for r in answered:
        q, s = _ids(r["evidence_quote"]), _ids(r["summary"])
        if q:
            id_recall.append(len(q & s) / len(q))
        if s:
            ids_in_quote.append(len(s & q) / len(s))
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
        "status_counts": statuses, "reason_counts": reasons,
        "section_at1_corrected": _ratio(sum(hit(r, "gold_corrected") for r in lab), len(lab)),
        "section_at1_strict": _ratio(sum(hit(r, "gold_strict") for r in strict), len(strict)),
        "strict_pairs": len(strict),
        "selection_at1_corrected": _ratio(sum(hit(r, "gold_corrected", False) for r in lab), len(lab)),
        "labelled_answered_rate": _ratio(sum(r["status"] == ANSWERED for r in lab), len(lab)),
        "unlabelled_no_evidence_rate": _ratio(sum(r["status"] == NO_EVIDENCE for r in unlab), len(unlab)),
        "validation_pass_rate": _ratio(len(answered), len(judged)),
        "identifier_recall": _ratio(sum(id_recall), len(id_recall)),
        "summary_ids_in_quote": _ratio(sum(ids_in_quote), len(ids_in_quote)),
        "latency_ms_per_document": {"p50": _pct(lat, .5), "p95": _pct(lat, .95), "max": _pct(lat, 1)},
        "latency_ms_per_top5": {"p50": _pct(top5_wall_ms, .5), "p95": _pct(top5_wall_ms, .95), "max": _pct(top5_wall_ms, 1)},
        "tokens": {"input_total": sum(tin), "output_total": sum(tout),
                   "input_mean": _ratio(sum(tin), len(tin)), "output_mean": _ratio(sum(tout), len(tout)),
                   "reported_calls": len(tin)},
        "cost_usd": cost, "price_per_m": {"input": price_in_per_m, "output": price_out_per_m},
    }


COMPARABLE_KEYS = ("input_sha256", "prompt_version", "corpus_fingerprint", "schema")


def compare(a: dict, b: dict) -> dict:
    """두 실행 결과(같은 입력·프롬프트·코퍼스) 비교. 조건이 다르면 ValueError."""
    diff = [k for k in COMPARABLE_KEYS if a["meta"].get(k) != b["meta"].get(k)]
    if diff:
        raise ValueError(f"runs are not comparable (different {', '.join(diff)})")
    keys = [k for k in a["metrics"] if not isinstance(a["metrics"][k], dict)]
    table = {k: (a["metrics"][k], b["metrics"].get(k)) for k in keys}
    pa = {(r["candidate_id"], r["item_no"], r["doc_key"]): r for r in a["rows"] if r["labelled"]}
    pb = {(r["candidate_id"], r["item_no"], r["doc_key"]): r for r in b["rows"] if r["labelled"]}
    both = sorted(set(pa) & set(pb))
    agree = sum(pa[k]["chosen_section"] == pb[k]["chosen_section"] and pa[k]["chose_section"] == pb[k]["chose_section"]
                for k in both)
    return {"a": a["meta"]["label"], "b": b["meta"]["label"], "metrics": table,
            "nested": {k: (a["metrics"][k], b["metrics"].get(k)) for k in a["metrics"] if isinstance(a["metrics"][k], dict)},
            "labelled_pairs_compared": len(both), "same_section_choice": agree}


def schema_fingerprint() -> str:
    """프롬프트·스키마 모양(소제목 수와 무관한 부분)의 해시 — 두 실행이 같은 계약을 썼는지 확인용."""
    from rag_service.document_focus import MAX_SUMMARY, PROMPT_VERSION, SYSTEM_PROMPT, focus_schema
    shape = json.dumps(focus_schema(["S1"]), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(f"{PROMPT_VERSION}\n{SYSTEM_PROMPT}\n{shape}\n{MAX_SUMMARY}".encode("utf-8")).hexdigest()[:16]
