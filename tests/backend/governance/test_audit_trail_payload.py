"""Audit Trail payload 변환 단위 테스트 (DB 없이 실행)."""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum

import pytest

from app.governance.audit_trail import AuditTrailError, EventType, to_json_value


@dataclass(frozen=True)
class FakeDocRef:
    document_id: uuid.UUID
    version: str
    sha256: str | None


class Color(StrEnum):
    RED = "RED"


def test_converts_common_types():
    doc_id = uuid.UUID("12345678-1234-5678-1234-567812345678")
    payload = {
        "doc": FakeDocRef(doc_id, "v1.0", None),
        "when": datetime(2026, 11, 5, 9, 0, tzinfo=UTC),
        "day": date(2026, 11, 5),
        "code": Color.RED,
        "ids": (doc_id,),
        "tags": {"b", "a"},
        "nested": {"ok": True, "n": 3},
    }
    assert to_json_value(payload) == {
        "doc": {"document_id": str(doc_id), "version": "v1.0", "sha256": None},
        "when": "2026-11-05T09:00:00+00:00",
        "day": "2026-11-05",
        "code": "RED",
        "ids": [str(doc_id)],
        "tags": ["a", "b"],  # set은 순서를 고정해서 저장
        "nested": {"ok": True, "n": 3},
    }


def test_unknown_object_is_rejected_not_stringified():
    with pytest.raises(AuditTrailError):
        to_json_value({"x": object()})


def test_non_string_key_is_rejected():
    with pytest.raises(AuditTrailError):
        to_json_value({1: "a"})


def test_event_names_match_contracts():
    # contracts §6.1 표에 있는 이름 26개
    assert len(EventType) == 39  # contracts §6.1 (2026-11-13 EVIDENCE_UPLOADED, #47에서 3개, #64에서 4개, #90에서 ACTION_ITEM_STATUS_CHANGED·SCHEDULE_CONFIRMED·SCHEDULE_CANCELLED, 2026-11-09 EVIDENCE_PRECHECKED, 2026-11-11 EVIDENCE_ANSWER_GENERATED 추가)
    assert all(name == member.value for name, member in EventType.__members__.items())
