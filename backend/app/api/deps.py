"""공통 의존성: DB 세션(요청 1건 = 트랜잭션 1개), 요청 주체(actor)."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Header, Request
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from app.api.errors import ApiError
from app.db.session import get_session
from app.governance.audit_trail import ActorContext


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
    x_actor_id: str | None = Header(default=None),
    x_actor_role: str | None = Header(default=None),
    x_actor_department: str | None = Header(default=None),
) -> ActorContext:
    """[MOCK] 요청 주체를 헤더(X-Actor-Id, X-Actor-Role, X-Actor-Department)에서 읽습니다.

    시연용 임시 방식입니다. 서버에 actor를 전달하는 방식과 역할 값 목록은 contracts §1·§9에서 TBD입니다.
    로그인 화면이 없는 시뮬레이션이라 헤더 값을 검증하지 않습니다 (contracts §0-2). 정해지면 이 함수만 바꿉니다.
    """
    if not x_actor_id or not x_actor_role:
        raise ApiError(403, "ACCESS_DENIED", "요청 주체(X-Actor-Id, X-Actor-Role)가 없습니다")
    return ActorContext(x_actor_id, x_actor_role, x_actor_department or None)
