"""A/B/C 화면 출력 후보 (오프라인 전용, 2026-11-15 요구사항 정정 반영). SIMULATION / NOT FOR REGULATORY USE.

**동결된 v4.0(`focus_v4.py`)은 바꾸지 않습니다.** 이 모듈은 저장된 v4 원출력을 재호출 없이 다시 검증해
"화면 출력 = A/B/C 세 가지"일 때 무엇이 보이는지 측정하기 위한 후보(`abc-candidate-1`)입니다. 운영·비교 조건으로 쓰려면 팀 합의 후 동결합니다.

- A 요청에 맞는 내용: 모델 역할 TARGET_RECORD이고 대상 불일치가 확인되지 않음 → 검증된 문장 요약 + 문장별 실제 소제목·페이지
- B 유사·관련 내용(참고): 그 외 검증된 문장이 하나라도 있으면 참고 요약 + 출처. 다른 Lot·사건·제품·개정이면 서버가 원문 값으로 대상 다름 안내
- C 관련 내용 없음: "이 문서에서 요청과 관련된 내용을 찾을 수 없습니다." — 요약·출처 없음, 원본 링크 유지
v4.0과 다른 점: (1) 문장 단위 검증 — 실패한 문장만 빼고 나머지를 표시(빠진 문장이 있으면 PARTIAL) / (2) 요구사항 근거 줄 밖의 줄을 쓴 문장도
그 문장의 근거 줄로 검사해 통과하면 표시(`LINK_MISMATCH` 문서 전체 보류 폐지) / (3) 대상 불일치는 요약을 지우지 않고 B로 표시 + 안내 /
(4) 참고 문서의 DIRECT 문장은 차단 대신 참고로 표시 / (5) 구버전 표시 오탐 수정("이전 유효기간 종료 해당 없음"은 구버전이 아님).
"""

from __future__ import annotations

import re

from rag_service.answer import JUDGMENT
from rag_service.document_focus import FOUND, Source
from rag_focus_eval import validator_v3s as S
from rag_focus_eval.v4 import focus_v4 as F

VERSION = "abc-candidate-1"
A, B, C = "A", "B", "C"
C_MESSAGE = "이 문서에서 요청과 관련된 내용을 찾을 수 없습니다."
REFERENCE_PREFIX = "(참고) "
NOT_APPLICABLE = re.compile(r"해당\s*없음")


def superseded_marker_fixed(lines):
    """v4.0 오탐 수정: 같은 줄에 '해당 없음'이 있으면(예: '이전 유효기간 종료 해당 없음') 구버전 표시로 보지 않음."""
    for ln in lines[:F.IDENTITY_HEAD]:
        m = F.SUPERSEDED.search(ln.text)
        if m and not NOT_APPLICABLE.search(ln.text):
            return m.group(0), ln
    return None


def _sources(nos, by_no, pages):
    out = []
    for no in sorted(set(nos)):
        ln = by_no[no]
        page = F.line_page(ln, pages)
        if page is None:
            return None
        src = Source(ln.section.section_path, page)
        if not ln.heading and src not in out:
            out.append(src)
    return out


def validate_abc(raw, lines, pages, request_text) -> dict:
    by_no = {ln.line_no: ln for ln in lines}
    res = {"display": C, "message": C_MESSAGE, "target_note": None, "target_note_sources": [], "sentences": [], "dropped": [],
           "scope": None, "model_role": None, "reason": None}
    if not isinstance(raw, dict) or raw.get("document_role") not in F.ROLES:
        res["reason"] = "INVALID_OUTPUT"
        return res
    role = res["model_role"] = raw["document_role"]
    doc_sq = F._sq("\n".join(ln.text for ln in lines))
    req_sq = F._sq(request_text)

    # 대상 다름 안내 (원문 값만): 코드 → 구버전 → 모델 불일치(확인된 것만) → 질문 코드 부재
    note, note_line = None, None
    cm = F.server_code_mismatch(request_text, lines)
    sup = superseded_marker_fixed(lines)
    cq = F.CURRENT_Q.search(request_text)
    mm = raw.get("mismatch") if isinstance(raw.get("mismatch"), dict) else {}
    qv, dv, li = mm.get("question_value"), mm.get("document_value"), mm.get("line")
    if cm:
        note, note_line = F.mismatch_note(cm[0], cm[1]), cm[2]
    elif sup and cq:
        note, note_line = F.version_note(cq.group(0), sup[0]), sup[1]
    elif (role == F.TARGET_MISMATCH and isinstance(qv, str) and isinstance(dv, str) and isinstance(li, int) and li in by_no
          and 2 <= len(qv.strip()) <= F.MAX_QUESTION_VALUE and 2 <= len(dv.strip()) <= F.MAX_DOCUMENT_VALUE
          and F._sq(qv) in req_sq and F._sq(dv) in F._sq(by_no[li].text) and F._sq(qv) != F._sq(dv) and F._sq(qv) not in doc_sq):
        note, note_line = F.mismatch_note(qv.strip(), dv.strip()), by_no[li]
    else:
        absent = F.request_codes_absent(request_text, lines)
        if absent:
            note = f"질문의 '{', '.join(absent)}'이(가) 이 문서에 없습니다. 같은 대상인지 확인이 필요합니다."
    if note_line is not None:
        s = _sources([note_line.line_no], by_no, pages)
        res["target_note_sources"] = [[x.section_path, x.page] for x in (s or [])]
    res["target_note"] = note

    reqs = raw.get("requirements") if isinstance(raw.get("requirements"), list) else []
    req_by_id = {F._rid(r["id"]): r for r in reqs if isinstance(r, dict) and isinstance(r.get("id"), str)}
    sents = raw.get("summary_sentences") if isinstance(raw.get("summary_sentences"), list) else []
    proc = F.is_procedure_document(lines)
    used, kept = set(), []
    for s in sents[:F.MAX_SENTENCES]:
        def drop(reason, s=s):
            res["dropped"].append({"text": s.get("text") if isinstance(s, dict) else None, "reason": reason})
        if (not isinstance(s, dict) or not isinstance(s.get("text"), str) or not s["text"].strip()
                or len(s["text"].strip()) > F.MAX_SENTENCE or not F._ids(s.get("evidence_lines")) or not s["evidence_lines"]
                or any(i not in by_no for i in s["evidence_lines"])):
            drop("INVALID_SENTENCE"); continue
        rids = [F._rid(x) for x in (s.get("requirement_ids") or []) if isinstance(x, str)]
        if not rids or any(r not in req_by_id or req_by_id[r].get("status") != FOUND for r in rids):
            drop("LINK_NOT_FOUND_REQUIREMENT"); continue  # 근거 없음으로 둔 요구사항에 연결 — 모델 자기모순
        ev = [by_no[i] for i in sorted(set(s["evidence_lines"]))]
        if all(ln.heading for ln in ev):
            drop("HEADING_ONLY"); continue
        text, kind = s["text"].strip(), s.get("kind")
        if JUDGMENT.search(text):
            drop("JUDGMENT_EXPRESSION"); continue
        if kind == F.REFERENCE and S.RECORD_CLAIM.search(text):
            drop("REFERENCE_AS_RECORD"); continue
        c = F.check_sentence_v4(text, ev, lines, request_text, superseded=sup, procedure_doc=proc)
        if not c.ok:
            drop(c.reason); continue
        srcs = _sources([ln.line_no for ln in ev], by_no, pages)
        if not srcs:
            drop("NO_SOURCE"); continue
        kept.append({"text": text, "kind": kind, "lines": [ln.line_no for ln in ev], "sources": [[x.section_path, x.page] for x in srcs]})
        used |= {ln.line_no for ln in ev}
    if sum(len(k["text"]) for k in kept) > F.MAX_SUMMARY:
        res["reason"] = "SUMMARY_TOO_LONG"
        res["dropped"] += [{"text": k["text"], "reason": "SUMMARY_TOO_LONG"} for k in kept]
        kept = []
    if not kept:
        res["reason"] = res["reason"] or ("ALL_SENTENCES_DROPPED" if sents else "NO_SENTENCES")
        return res  # C
    direct_ok = role == F.TARGET_RECORD and note is None
    display = A if direct_ok and any(k["kind"] == F.DIRECT for k in kept) else B
    for k in kept:
        k["shown_as"] = "DIRECT" if (display == A and k["kind"] == F.DIRECT) else "REFERENCE"
    found = {F._rid(r["id"]) for r in reqs if isinstance(r, dict) and r.get("status") == FOUND}
    scope = "FULL" if (display == A and not res["dropped"] and raw.get("answer_scope") == "FULL" and found == set(req_by_id)) else "PARTIAL"
    parts = ([res["target_note"]] if note else []) + [(k["text"] if k["shown_as"] == "DIRECT" else REFERENCE_PREFIX + k["text"]) for k in kept]
    res.update({"display": display, "message": " ".join(parts), "sentences": kept, "scope": scope,
                "sources": [list(x) for x in dict.fromkeys(tuple(s) for k in kept for s in k["sources"])]})
    return res
