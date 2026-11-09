"""공통 오류 응답 (contracts §2): {"error": {"code", "message", "details", "request_id"}}.

모든 응답 헤더에 X-Request-ID를 붙입니다. 요청에 X-Request-ID가 있으면 그 값을 씁니다.
"""

from __future__ import annotations

import logging
import uuid

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.orm.exc import StaleDataError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.governance import release_gate, state_machine
from app.governance.actor_check import ActorRejected
from app.governance.queries import QueryError
from app.governance.session_guard import SessionClosed

logger = logging.getLogger(__name__)

# contracts §2 — 2026-11-06 세 명 합의로 확정
NOT_FOUND = "NOT_FOUND"
VALIDATION_ERROR = "VALIDATION_ERROR"
ROW_VERSION_CONFLICT = "ROW_VERSION_CONFLICT"  # 다른 사람이 먼저 저장함 (예전 INVALID_STATE_TRANSITION + reason STALE_VERSION)


class ApiError(Exception):
    """라우터에서 직접 내는 API 오류."""

    def __init__(self, status: int, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details or {}


# 도메인 예외 → (HTTP 상태, 코드, details). 위에서부터 먼저 맞는 것을 씁니다 (하위 클래스를 먼저).
DOMAIN_ERRORS: list[tuple[type[Exception], int, str, dict]] = [
    (SessionClosed, 409, "INVALID_STATE_TRANSITION", {"reason": "AUDIT_SESSION_CLOSED"}),  # contracts §3.5
    (state_machine.StaleVersion, 409, ROW_VERSION_CONFLICT, {}),
    (StaleDataError, 409, ROW_VERSION_CONFLICT, {}),  # ORM row_version(version_id_col) 충돌. 전에는 500으로 나갔음
    (state_machine.NotFound, 404, NOT_FOUND, {}),
    (state_machine.InvalidTransition, 409, "INVALID_STATE_TRANSITION", {}),  # EvidenceError 포함
    (release_gate.NotFound, 404, NOT_FOUND, {}),
    (release_gate.HashMismatch, 409, "HASH_MISMATCH", {}),  # contracts §3.2
    (release_gate.VersionMismatch, 409, "VERSION_MISMATCH", {}),
    (release_gate.InvalidStateTransition, 409, "INVALID_STATE_TRANSITION", {}),
    (release_gate.ReleaseError, 422, VALIDATION_ERROR, {}),
    (QueryError, 422, VALIDATION_ERROR, {}),
]


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "") or ""


def error_response(request: Request, status: int, code: str, message: str, details: dict | None = None):
    body = {"error": {"code": code, "message": message, "details": details or {}, "request_id": _request_id(request)}}
    return JSONResponse(status_code=status, content=body, headers={"X-Request-ID": _request_id(request)})


def install(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        request.state.request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError):
        return error_response(request, exc.status, exc.code, exc.message, exc.details)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        # 직접 만든 검증(field_validator)이 실패하면 errors()의 ctx에 예외 객체가 들어 있어 그대로는 JSON이 안 됨 → 500.
        # jsonable_encoder로 문자열로 바꿉니다.
        errors = jsonable_encoder(exc.errors(), custom_encoder={Exception: str})
        return error_response(request, 422, VALIDATION_ERROR, "입력 값이 올바르지 않습니다", {"errors": errors})

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        code = NOT_FOUND if exc.status_code == 404 else f"HTTP_{exc.status_code}"
        return error_response(request, exc.status_code, code, str(exc.detail))

    @app.exception_handler(ActorRejected)
    async def _actor_rejected(request: Request, exc: ActorRejected):
        return error_response(request, 403, "ACCESS_DENIED", str(exc), {"reason": exc.reason})

    for exc_type, status, code, details in DOMAIN_ERRORS:

        def make(status=status, code=code, details=details):
            async def _domain(request: Request, exc: Exception):
                return error_response(request, status, code, str(exc), details)

            return _domain

        app.add_exception_handler(exc_type, make())

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception):
        # 내부 정보(스택, SQL 등)는 응답에 넣지 않고 로그에만 남깁니다
        logger.exception("처리하지 못한 오류 (request_id=%s)", _request_id(request))
        return error_response(request, 500, "INTERNAL_ERROR", "서버 오류가 발생했습니다")
