"""AuditFlow AI 백엔드 API 진입점 (공용, 처음 추가: 신예림).

실행 (backend/ 폴더에서):  DATABASE_URL=... uvicorn app.main:app --reload

라우터 등록: 각 담당자는 자기 라우터 파일(app/api/<영역>.py)을 만들고 아래 ROUTERS에 한 줄만 추가합니다.
모든 라우터는 APIRouter(route_class=TransactionalRoute)로 만들어, 요청 1건 = 트랜잭션 1개를 지킵니다.
"""

from fastapi import FastAPI

from app.api import action_items, audit_requests, errors, export, front_room, governance, health, people, schedule, search
from app.api import action_item_evidence

API_PREFIX = "/api/v1"  # contracts §2

ROUTERS = [
    health.router,  # 공용: 상태 확인
    governance.router,  # 신예림: 증빙·검증·Error Ticket·QA·공개 승인
    search.router,  # 최윤지: 검색 POST /search (런타임 미설정이면 503 SEARCH_UNAVAILABLE, contracts §5-A)
    action_item_evidence.router,  # 최윤지: Action Item ID 자동 검색·참고 답변 (PROPOSED, contracts §5-K)
    action_items.router,  # 유수환: Action Item 조회·수정·확정(부서·담당자 배정)·수동 추가
    audit_requests.router,  # 유수환: 감사 요청 등록 + Action Item 추출(DRAFT)
    schedule.router,  # 유수환: 일정 배치(=확정)·취소·조회 (contracts §3.4)
    people.router,  # 유수환: 인원 조회 (읽기 전용, ADR-011 보완)
    front_room.router,  # 유수환: Front Room 결과 기록·조회 (contracts §5-H)
    export.router,  # 유수환: ZIP Export (요청마다 Release Gate 재판정, contracts §7)
]


def create_app() -> FastAPI:
    app = FastAPI(
        title="AuditFlow AI API",
        description="SIMULATION / NOT FOR REGULATORY USE — 합성 데이터 기반 시뮬레이션",
        version="0.1.0",
    )
    errors.install(app)
    for router in ROUTERS:
        app.include_router(router, prefix=API_PREFIX)
    return app


app = create_app()
