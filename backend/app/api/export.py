"""ZIP Export API (담당: 유수환). contracts §3 "ZIP Export 다운로드", §5-C, §7.

POST /api/v1/audit-sessions/{audit_session_id}/export → application/zip
- QA_HEAD만. 요청마다 Release Gate를 다시 판정하고, 통과한 문서만 넣습니다 (app.export.service).
- 막히면(NOTHING_TO_EXPORT, 파일 변경) Release Gate 판정·EXPORT_BLOCKED 기록을 commit한 뒤 409를 냅니다
  (예외 응답은 TransactionalRoute가 commit하지 않아서).
- 다운로드는 기록(EXPORT_COMPLETED)을 남기는 동작이라 GET이 아니라 POST입니다.
"""

from __future__ import annotations

import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.api.deps import TransactionalRoute, get_actor, get_db
from app.api.errors import ApiError
from app.export import service
from app.governance import file_access
from app.governance.audit_trail import ActorContext
from app.governance.release_gate import HashMismatch

router = APIRouter(route_class=TransactionalRoute, tags=["zip export (유수환)"])


@router.post("/audit-sessions/{audit_session_id}/export", response_class=Response)
def export_session_zip(
    audit_session_id: uuid.UUID, db: Session = Depends(get_db), actor: ActorContext = Depends(get_actor)
) -> Response:
    """공개 승인 문서 ZIP. 감사 종료 전후 모두 됩니다 (§3.5). 종료 ≠ 공개 승인 (§7-8)."""
    try:
        result = service.export_zip(
            db, audit_session_id=audit_session_id, actor=actor, files_dir=file_access.configured_files_dir()
        )
    except file_access.FileStoreUnavailable as exc:
        raise ApiError(503, "FILE_UNAVAILABLE", str(exc), {"reason": "FILE_STORE_NOT_CONFIGURED"}) from exc
    except service.NothingToExport as exc:
        db.commit()
        raise ApiError(409, service.NOTHING_TO_EXPORT, str(exc)) from exc
    except HashMismatch as exc:
        db.commit()
        raise ApiError(409, "HASH_MISMATCH", str(exc), {"reason": "FILE_CHANGED_AFTER_GATE"}) from exc
    return Response(
        content=result.content,
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename=\"{result.file_name}\"; filename*=UTF-8''{quote(result.file_name)}",
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Export-Document-Count": str(result.document_count),
        },
    )
