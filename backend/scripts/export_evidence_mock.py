"""증빙 패널 MOCK 데이터 생성 — 실제 Rule Engine·Context Checker 판정 결과를 프론트 MOCK으로 내보냅니다. (담당: 신예림)

사용법 (backend/ 폴더에서, DB 필요 없음, 본문 검사에 pymupdf 필요):
    python -m scripts.export_evidence_mock > ../frontend/src/features/evidence/mockData.ts

프론트 MOCK이 판정 규칙을 TypeScript로 다시 만들지 않도록, 문서별 판정(finding)은 여기서 실제 코드로 계산해 둡니다.
범위·요청 코드는 프론트 MOCK Action Item(frontend/src/mocks/index.ts, 유수환)과 같은 값을 씁니다.
"""

from __future__ import annotations

import json
import sys
import uuid
from dataclasses import replace
from pathlib import Path

from app.db.enums import Severity
from app.governance.context_checker import CONTEXT_RULE_SET_VERSION, check_pages
from app.governance.rule_engine import RULE_SET_VERSION, DocRef, DocumentFacts, run_document_rules
from app.master_data import MATRIX_VERSION
from scripts.evaluate_rules import SCENARIO_SCOPE
from scripts.seed_documents import build_records

BACKEND = Path(__file__).resolve().parents[1]
DUMMY = BACKEND / "dummy_data"

# 프론트 MOCK Action Item (frontend/src/mocks/index.ts) → 후보 문서. 정상 문서와 함정 문서를 섞음
ITEMS = {
    "00000000-0000-4000-8000-0000000000b1": {  # Validation Report — P-01, Lot 제한 없음, CHG-2507
        "scope": {"product_code": "P-01", "lot_code": None, "change_number": "CHG-2507"},
        "candidates": ["DOC-036", "DOC-041", "DOC-039", "DOC-040", "DOC-038"],
    },
    "00000000-0000-4000-8000-0000000000b2": {  # Stability Test — P-01, Lot 제한 없음, CHG-2507
        "scope": {"product_code": "P-01", "lot_code": None, "change_number": "CHG-2507"},
        "candidates": ["DOC-056", "DOC-058", "DOC-060", "DOC-012"],
    },
}


def main() -> int:
    sys.path.insert(0, str(BACKEND.parent / "ai"))
    from pdf_parser import InMemoryPageStore, PdfPageService

    records = {r["doc_key"]: r for r in build_records(next(DUMMY.glob("*.xlsx")), DUMMY)}
    registry = {
        r["id"]: DocumentFacts(
            document_id=r["id"], document_number=r["document_number"], version=r["version"], sha256=r["sha256"],
            document_type=r["document_type"], approval_status=r["approval_status"],
            disclosure_class=r["disclosure_class"], effective_from=r["effective_from"],
            effective_to=r["effective_to"], product_code=r["product_code"], lot_code=r["lot_code"],
            change_number=r["change_number"], evidence_type_code=r["evidence_type_code"],
        )  # fmt: skip
        for r in records.values()
    }
    parser = PdfPageService(InMemoryPageStore())
    out = {}
    for item_id, spec in ITEMS.items():
        scope = replace(SCENARIO_SCOPE, **spec["scope"])
        docs = []
        for key in spec["candidates"]:
            rec = records[key]
            facts = registry[rec["id"]]
            ref = DocRef(facts.document_id, facts.version, facts.sha256)
            parser.parse_document(DUMMY / rec["file_name"], rec["id"], rec["version"])
            findings = run_document_rules(ref, facts, scope, registry) + check_pages(ref, parser.get_document_pages(ref))
            docs.append({
                "doc_key": key,
                "title": rec["title"],
                "evidence_type_code": rec["evidence_type_code"],
                "document": {"document_id": str(facts.document_id), "version": facts.version, "sha256": facts.sha256},
                "findings": [
                    {"error_code": f.error_code.value, "severity": f.severity.value, "rule_id": f.rule_id, "message": f.message}
                    for f in sorted(findings, key=lambda f: (f.severity != Severity.BLOCKING, f.rule_id))
                ],
            })  # fmt: skip
        out[item_id] = docs

    versions = {"rule_set_version": RULE_SET_VERSION, "context_rule_set_version": CONTEXT_RULE_SET_VERSION,
                "matrix_version": MATRIX_VERSION}  # fmt: skip
    print("// ⚠️ MOCK 데이터 — 자동 생성 파일입니다. 직접 고치지 마세요. (담당: 신예림)")
    print("// 생성: cd backend && python -m scripts.export_evidence_mock > ../frontend/src/features/evidence/mockData.ts")
    print("// 문서별 판정(findings)은 실제 Rule Engine·Context Checker 결과입니다 (프론트에서 규칙을 다시 만들지 않음).")
    print(f"export const MOCK_RULE_VERSIONS = {json.dumps(versions, ensure_ascii=False)} as const;")
    print(f"export const MOCK_CANDIDATES_BY_ITEM = {json.dumps(out, ensure_ascii=False, indent=2)} as const;")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
