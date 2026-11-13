"""backend/ 코드를 import할 수 있게 경로를 추가하고, DB 테스트 공통 픽스처를 둡니다."""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
TESTS_DIR = Path(__file__).resolve().parent  # 공용 테스트 도우미(support_people 등)를 import하려고
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))


# ---------- DB 테스트 공통 픽스처 (담당: 신예림) ----------
# 실제 PostgreSQL이 필요합니다. 테스트 전용 DB의 URL을 TEST_DATABASE_URL로 주세요.
# 이 DB의 테이블은 테스트마다 지우고 다시 만듭니다. 개발용 DB 주소를 넣지 마세요.
# (API 테스트도 쓰도록 tests/backend/db/conftest.py에서 옮겼습니다.)

import os  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402

from app.db import session as db_session  # noqa: E402


def _alembic_config() -> Config:
    return Config(str(BACKEND_DIR / "alembic.ini"))


@pytest.fixture(scope="session")
def test_database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.fail(
            "TEST_DATABASE_URL이 없습니다. 테스트 전용 PostgreSQL DB URL을 지정하세요. "
            "예: postgresql+psycopg://<user>:<password>@localhost:5432/auditflow_test"
        )
    return url


@pytest.fixture
def migrated_db(test_database_url, monkeypatch):
    """빈 DB에 마이그레이션을 끝까지 적용한 엔진을 줍니다. 테스트가 끝나면 모두 되돌립니다."""
    monkeypatch.setenv("DATABASE_URL", test_database_url)
    db_session.get_engine.cache_clear()
    cfg = _alembic_config()
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    engine = create_engine(test_database_url)
    yield engine
    engine.dispose()
    db_session.get_engine.cache_clear()
    command.downgrade(cfg, "base")


@pytest.fixture
def alembic_config():
    return _alembic_config()


# ---------- API 테스트용 인원 (요청 주체 공통 확인, 담당: 신예림) ----------
# get_actor가 people으로 요청 주체를 확인하므로, API 테스트는 등록된 사람으로 요청해야 합니다.
# 시연 인원 시드(유수환, scripts.seed_people) + 테스트 전용 3명을 넣습니다.
#   demo-user, demo-limited(예전 '제한 사용자' — 2026-11-12 사람별 열람 권한표 삭제로 지금은 모든 문서), admin-1(ADMIN — 문서 권한 없음 검증)
TEST_ONLY_PEOPLE = (
    ("demo-user", "테스트 사용자", ("ASSIGNEE", "REVIEWER", "QA", "SCRIBE")),
    ("demo-limited", "테스트 제한 사용자", ("ASSIGNEE",)),
    ("admin-1", "테스트 관리자", ("ADMIN",)),
)


@pytest.fixture
def api_people(migrated_db):
    from sqlalchemy.orm import Session

    from app.db.models import Person
    from scripts.seed_people import seed_people

    with Session(migrated_db) as s, s.begin():
        seed_people(s)
        s.add_all(Person(person_id=pid, name=name, department_code="QA", roles=list(roles)) for pid, name, roles in TEST_ONLY_PEOPLE)
    return migrated_db
