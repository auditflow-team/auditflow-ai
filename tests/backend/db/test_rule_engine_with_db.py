"""DB에 시드한 실제 더미 문서로 Rule Engine을 돌려 봅니다."""

import uuid
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import RuleErrorCode
from app.db.models import Document
from app.governance.rule_engine import DocRef, DocumentFacts, ValidationScope, validate
from scripts import seed_documents

DUMMY_DIR = Path(__file__).resolve().parents[3] / "backend" / "dummy_data"
SCOPE = ValidationScope(
    reference_date=date(2026, 11, 5),
    product_code="P-01",
    lot_code="L-2507",
    change_number="CHG-2507",
    required_evidence_codes=("SOP",),  # 시드가 채운 documents.evidence_type_code와 비교
)


def _registry(engine) -> dict[uuid.UUID, DocumentFacts]:
    with Session(engine) as s:
        return {d.id: DocumentFacts.from_model(d) for d in s.scalars(select(Document))}


def _ref(registry, doc_key_engine, key):
    with Session(doc_key_engine) as s:
        doc = s.scalars(select(Document).where(Document.doc_key == key)).one()
    facts = registry[doc.id]
    return DocRef(facts.document_id, facts.version, facts.sha256)


def test_seeded_documents_are_judged_from_stored_values(migrated_db):
    xlsx = next(DUMMY_DIR.glob("*.xlsx"))
    assert seed_documents.main(["--metadata", str(xlsx), "--files", str(DUMMY_DIR)]) == 0
    registry = _registry(migrated_db)

    current = validate(uuid.uuid4(), [_ref(registry, migrated_db, "DOC-002")], SCOPE, registry)
    assert current.passed, current.findings

    old = validate(uuid.uuid4(), [_ref(registry, migrated_db, "DOC-001")], SCOPE, registry)
    assert not old.passed
    assert RuleErrorCode.WRONG_VERSION in {f.error_code for f in old.findings}

    restricted = validate(uuid.uuid4(), [_ref(registry, migrated_db, "DOC-012")], SCOPE, registry)
    assert RuleErrorCode.RESTRICTED in {f.error_code for f in restricted.findings}
