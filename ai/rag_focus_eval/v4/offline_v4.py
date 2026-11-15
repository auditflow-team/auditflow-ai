"""오프라인(호출 없음): GPT v3 저장 응답에 v4 서버 규칙·문장 검사만 적용 — "모델은 그대로, 검증만 v4"일 때 무엇이 바뀌는가.

v3 원출력에는 역할이 없으므로 모델 역할을 TARGET_RECORD로, 문장 종류를 DIRECT로 두고 ``validate_focus_v4``를 돌립니다.
그래서 이 결과는 v4 모델 출력의 예측이 아니라 **서버 규칙(코드·구버전 불일치, 대상 키 부재)과 추가 문장 검사의 효과**만 보여 줍니다.

    python -m rag_focus_eval.v4.offline_v4 <gpt_v3_full.json> <out.json>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from rag_focus_eval.v4 import evaluate_v4 as E
from rag_focus_eval.v4 import focus_v4 as F
from rag_focus_eval.v4.cli_v4 import DEFAULT_LABELS, _runtime


def as_v4_raw(raw3: dict) -> dict:
    return {"target": {"descriptor": "", "keys": []}, "document_identity": {"lines": [], "keys": []},
            "document_role": F.TARGET_RECORD, "mismatch": {"question_value": "", "document_value": "", "line": 0},
            "requirements": raw3.get("requirements") or [],
            "summary_sentences": [{**s, "kind": F.DIRECT} for s in (raw3.get("summary_sentences") or []) if isinstance(s, dict)],
            "answer_scope": raw3.get("answer_scope")}


def main(argv=None) -> int:
    argv = argv or sys.argv[1:]
    src, out = argv[0], argv[1]
    if Path(out).exists():
        print(f"refuse to overwrite {out}", file=sys.stderr)
        return 2
    v3 = json.loads(Path(src).read_text(encoding="utf-8"))
    chunks, page_source, cfg, info = _runtime()
    docs = E.documents_by_key(chunks)
    labels = E.load_labels(DEFAULT_LABELS)
    rows, changed = [], []
    for r in v3["rows"]:
        ref, _title = docs[r["doc_key"]]
        lines = F.build_lines(F.build_sections(chunks, ref))
        raw3 = r.get("raw") if isinstance(r.get("raw"), dict) else None
        base = {**r, "item": f"{r['candidate_id']}#{r['item_no']}"}
        if not raw3:  # 호출 전 차단 등
            rows.append({**E.v3_rows_as_v4([r])[0], "v3_status": r["status"]})
            continue
        v = F.validate_focus_v4(as_v4_raw(raw3), lines, page_source(ref), r["request_text"])
        new = {**base, "status": v.status, "reason": v.reason, "role": v.role, "model_role": None,
               "summary": v.summary, "answer_scope": v.scope, "message": F.display_message(v),
               "sentences": [{"text": s.text, "kind": s.kind, "lines": list(s.lines), "sources": [[x.section_path, x.page] for x in s.sources]}
                             for s in v.sentences],
               "sources": [[s.section_path, s.page] for s in v.sources], "role_sources": [[s.section_path, s.page] for s in v.role_sources],
               "finish_reason": None, "prompt_sha256": None, "prompt_chars": None, "v3_status": r["status"], "v3_reason": r["reason"]}
        rows.append(new)
        if (r["status"], None if r["status"] != "ANSWERED" else F.TARGET_RECORD) != (v.status, v.role if v.status == "ANSWERED" else None):
            lab = labels.get((new["item"], r["doc_key"])) or {}
            changed.append({"item": new["item"], "doc": r["doc_key"], "v3": [r["status"], r["reason"]],
                            "v4_rules": [v.status, v.reason, v.role], "label": [lab.get("role"), lab.get("confidence")]})
    base_rows = E.v3_rows_as_v4(v3["rows"])
    res = {"source": src, "source_sha256": E.file_sha256(src), "labels_sha256": E.file_sha256(DEFAULT_LABELS),
           "contract": F.contract_fingerprint(), "corpus_fingerprint": info.fingerprint,
           "note": "v3 원출력 + v4 서버 규칙·검사 (모델 역할 없음 → TARGET_RECORD로 둠). v4 모델 성능이 아님.",
           "metrics_v3_as_is": {"roles": E.role_metrics(base_rows, labels), "sources": E.source_metrics(base_rows),
                                "status": E.status_metrics(base_rows)},
           "metrics_v3_with_v4_rules": {"roles": E.role_metrics(rows, labels), "sources": E.source_metrics(rows),
                                        "status": E.status_metrics(rows)},
           "changed": changed}
    Path(out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"changed": len(changed), "changes": changed,
                      "roles_HM_v3": {k: res["metrics_v3_as_is"]["roles"]["HM"][k] for k in ("role_accuracy", "non_target_content_shown", "over_hold_rate", "proper_hold_rate", "mismatch_recall")},
                      "roles_HM_v3_rules": {k: res["metrics_v3_with_v4_rules"]["roles"]["HM"][k] for k in ("role_accuracy", "non_target_content_shown", "over_hold_rate", "proper_hold_rate", "mismatch_recall", "mismatch_precision")}},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
