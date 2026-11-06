"""문서 파일 내부 열람 (담당: 신예림). contracts §3 "문서 파일 열람", §6.1 DOCUMENT_VIEWED·ACCESS_DENIED.

Back Room에서 담당자가 PDF를 띄워 보는 **내부 열람**입니다. 외부 공개가 아닙니다.
- Front Room에서 감독관에게 보여주는 것은 '문서 제시'(§5-G)로 따로 합니다. 거기서는 Release Gate를 다시 판정합니다.
- 그래서 여기서는 공개 승인을 보지 않고, 검색과 같은 ACL 범위(acl.search_allowed_document_ids)로 판정합니다.

판정 순서 (앞에서 막히면 뒤는 보지 않음)
1. 검색 권한이 있는 사용자인지 (아무것도 조회하기 전)  → AccessDenied (403)
2. Action Item이 있는지                              → NotFound (404)
3. 문서가 허용 범위 안인지. **없는 문서도 범위 밖과 똑같이 403** → AccessDenied (403)
   권한 없는 사람이 404·403 차이로 존재 여부나 버전·해시 일치 여부를 알지 못하게 합니다 (최윤지 요청).
   1·3에서 막히면 ACCESS_DENIED를 기록
3. 요청 DocRef의 버전·해시 = 등록 값            → VersionMismatch / HashMismatch (409)
4. 파일 저장 위치 설정                         → FileStoreUnavailable (503)
5. 실제 파일 바이트의 해시 = 등록 해시           → 파일 없음 NotFound (404), 다르면 HashMismatch (409)
6. DOCUMENT_VIEWED 기록 후 **해시를 확인한 그 바이트**를 돌려줌 (확인 뒤 파일이 바뀌어도 다른 내용이 나가지 않음)
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from app.db.models import ActionItem, Document
from app.governance.acl import AclDenied, ensure_search_grant, search_allowed_document_ids
from app.governance.actor_check import ensure_document_access
from app.governance.audit_trail import ActorContext, EventType, record_event
from app.governance.release_gate import DocRef, HashMismatch, NotFound, VersionMismatch

FILES_DIR_ENV = "DOCUMENT_STORAGE_PATH"  # .env.example 기존 변수 (문서 파일 저장 경로)


class AccessDenied(Exception):
    """ACL로 막힘. ACCESS_DENIED 기록이 세션에 추가된 상태입니다 (호출자가 commit해야 남음)."""


class FileStoreUnavailable(Exception):
    """파일 저장 위치가 설정되지 않음."""


@dataclass(frozen=True)
class DocumentFile:
    document: DocRef
    file_name: str
    content: bytes


def configured_files_dir() -> Path | None:
    root = os.environ.get(FILES_DIR_ENV)
    return Path(root) if root else None


def require_files_dir(files_dir: Path | None) -> Path:
    if files_dir is None:
        raise FileStoreUnavailable(f"문서 파일 저장 위치({FILES_DIR_ENV})가 설정되지 않았습니다")
    return files_dir


def _deny(session: Session, actor: ActorContext, item: ActionItem | None, item_id, ref: DocRef, reason: str) -> AccessDenied:
    record_event(
        session, event_type=EventType.ACCESS_DENIED, actor=actor, entity_type="document",
        entity_id=ref.document_id, audit_session_id=item.audit_session_id if item else None,
        payload={"action": "DOCUMENT_VIEW", "document": ref, "action_item_id": item_id, "reason": reason},
    )  # fmt: skip
    return AccessDenied(reason)


def read_verified_bytes(files_dir: Path, doc: Document) -> bytes:
    """저장 폴더 안의 파일을 읽고, 바이트 해시가 등록 해시와 같을 때만 돌려줍니다 (문서 제시 API도 사용).

    확인한 이 바이트를 그대로 보내야 합니다. 다시 읽으면 확인 뒤 바뀐 파일이 나갈 수 있습니다.
    """
    if not doc.file_name:
        raise NotFound(f"문서 {doc.doc_key}에 등록된 파일이 없습니다")
    root = files_dir.resolve()
    path = (root / doc.file_name).resolve()
    if not path.is_relative_to(root) or not path.is_file():  # 폴더 밖 경로(../)는 없는 파일로 취급
        raise NotFound(f"문서 파일이 없습니다: {doc.file_name}")
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != doc.sha256:
        raise HashMismatch("저장된 파일이 등록 해시와 다릅니다 (파일이 바뀌었을 수 있음)")
    return content


def open_document_file(
    session: Session,
    *,
    actor: ActorContext,
    action_item_id,
    ref: DocRef,
    files_dir: Path | None,
) -> DocumentFile:
    ensure_document_access(actor)  # ADMIN은 문서 권한 없음
    try:
        ensure_search_grant(actor)
    except AclDenied as exc:
        raise _deny(session, actor, None, action_item_id, ref, f"ACTOR_NOT_REGISTERED: {exc}") from exc
    item = session.get(ActionItem, action_item_id)
    if item is None:
        raise NotFound(f"Action Item {action_item_id}이(가) 없습니다")
    doc = session.get(Document, ref.document_id)
    if doc is None or doc.id not in search_allowed_document_ids(session, actor, item):
        raise _deny(session, actor, item, item.id, ref, "OUTSIDE_ACL_SCOPE")  # 없는 문서도 같은 응답

    if ref.version != doc.version:
        raise VersionMismatch(f"요청 버전 {ref.version}이(가) 등록 버전 {doc.version}과 다릅니다")
    if ref.sha256 != doc.sha256:
        raise HashMismatch("요청 해시가 등록 해시와 다릅니다")
    content = read_verified_bytes(require_files_dir(files_dir), doc)

    record_event(
        session, event_type=EventType.DOCUMENT_VIEWED, actor=actor, entity_type="document",
        entity_id=doc.id, audit_session_id=item.audit_session_id,
        payload={"purpose": "INTERNAL_VIEW", "document": ref, "action_item_id": item.id},
    )  # fmt: skip
    return DocumentFile(ref, doc.file_name, content)
