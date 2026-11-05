"""DB 테스트 공통 픽스처 (담당: 신예림).

실제 PostgreSQL이 필요합니다. 테스트 전용 DB의 URL을 TEST_DATABASE_URL로 주세요.
이 DB의 테이블은 테스트마다 지우고 다시 만듭니다. 개발용 DB 주소를 넣지 마세요.
"""

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine

from app.db import session as db_session

BACKEND_DIR = Path(__file__).resolve().parents[3] / "backend"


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
