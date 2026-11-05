"""DB 연결. 접속 정보는 환경변수 DATABASE_URL로만 받습니다 (.env.example 참고)."""

import os
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "DATABASE_URL 환경변수가 없습니다. "
            "예: postgresql+psycopg://<user>:<password>@localhost:5432/<db>"
        )
    return url


@lru_cache
def get_engine() -> Engine:
    return create_engine(database_url(), pool_pre_ping=True)


def get_session() -> Session:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)()
