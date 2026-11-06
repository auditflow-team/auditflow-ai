"""공통 의존성: DB 세션(요청 1건 = 트랜잭션 1개), 요청 주체(actor)."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, Header, Request
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.db.session import get_session
from app.governance.actor_check import ActorRejected, verify_actor
from app.governance.audit_trail import ActorContext, EventType, record_event


def get_db(request: Request) -> Iterator[Session]:
    """요청마다 세션 하나. commit은 TransactionalRoute가 응답을 돌려주기 직전에 합니다.

    여기(yield 뒤)에서 commit하지 않는 이유: FastAPI는 yield 뒤 코드를 응답을 만든 다음에 실행해서,
    commit이 실패해도 클라이언트는 성공(200)을 받습니다. 그러면 '기록에 실패하면 업무 변경도
    완료로 처리하지 않는다'(contracts §5-D)가 깨집니다. 여기서는 닫기(=commit 안 된 변경 취소)만 합니다.
    """
    session = get_session()
    request.state.db = session
    try:
        yield session
    finally:
        session.close()


class TransactionalRoute(APIRoute):
    """처리기가 정상으로 끝나면 응답을 돌려주기 **전에** commit합니다.

    commit이 실패하면 오류 응답이 나가고 변경은 저장되지 않습니다. 처리기에서 예외가 나면 commit하지 않습니다.
    모든 라우터는 APIRouter(route_class=TransactionalRoute)로 만듭니다.
    """

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def transactional_handler(request: Request):
            response = await handler(request)
            session: Session | None = getattr(request.state, "db", None)
            if session is not None:
                session.commit()
            return response

        return transactional_handler


def get_actor(
    request: Request,
    x_actor_id: str | None = Header(default=None),
    x_actor_role: str | None = Header(default=None),
    x_actor_department: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> ActorContext:
    """요청 주체를 헤더(X-Actor-Id, X-Actor-Role)에서 읽고 인원 등록표(people)로 확인합니다.

    [MOCK] 로그인이 없는 시뮬레이션이라 헤더로 받습니다 (화면의 시연용 역할 전환, contracts §1·§9).
    공통 확인 (2026-11-06 합의, acl.md §6): 미등록·비활성·계약에 없는 역할·등록되지 않은 역할 → 403 ACCESS_DENIED.
    - 부서는 헤더 값을 믿지 않고 등록표 값으로 바꿉니다 (X-Actor-Department는 무시).
    - 거부는 ACCESS_DENIED로 기록하고 저장한 뒤 403을 냅니다 (예외 응답은 TransactionalRoute가 commit하지 않아서).
    """
    if not x_actor_id or not x_actor_role:
        raise ApiError(403, "ACCESS_DENIED", "요청 주체(X-Actor-Id, X-Actor-Role)가 없습니다", {"reason": "NO_ACTOR"})
    claimed = ActorContext(x_actor_id, x_actor_role, None)
    try:
        person = verify_actor(db, claimed)
    except ActorRejected as exc:
        # 기록 칸 길이(actor_id 64, actor_role 32, entity_id 64)를 넘는 헤더·경로로 기록이 실패(500)하지 않게 자름
        route = request.scope.get("route")
        record_event(
            db, event_type=EventType.ACCESS_DENIED,
            actor=ActorContext(x_actor_id[:64], x_actor_role[:32], None), entity_type="api_request",
            entity_id=(getattr(route, "name", None) or "unknown")[:64],
            payload={"method": request.method, "path": request.url.path, "reason": exc.reason},
        )  # fmt: skip
        db.commit()
        raise ApiError(403, "ACCESS_DENIED", "요청 주체를 확인할 수 없습니다", {"reason": exc.reason}) from exc
    return ActorContext(person.person_id, x_actor_role, person.department_code)
