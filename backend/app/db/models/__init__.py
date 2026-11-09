"""모든 모델을 여기서 import 해야 Alembic이 테이블을 인식합니다."""

from app.db.models.audit import ActionItem, AuditRequest, AuditSession, Auditor, DepartmentAssignment
from app.db.models.audit_trail import AuditEvent
from app.db.models.document import Document
from app.db.models.front_room import FrontRoomResultRecord
from app.db.models.governance import ErrorTicket, EvidenceSelection, ReleaseApproval
from app.db.models.people import DefaultAssignee, Person
from app.db.models.schedule import ScheduleSlot
from app.db.models.search import DocumentChunk, DocumentPage

__all__ = [
    "ActionItem",
    "AuditEvent",
    "AuditRequest",
    "AuditSession",
    "Auditor",
    "DefaultAssignee",
    "DepartmentAssignment",
    "Document",
    "DocumentChunk",
    "DocumentPage",
    "ErrorTicket",
    "FrontRoomResultRecord",
    "EvidenceSelection",
    "Person",
    "ReleaseApproval",
    "ScheduleSlot",
]
