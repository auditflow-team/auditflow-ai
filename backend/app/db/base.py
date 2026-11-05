"""SQLAlchemy Declarative Base와 공통 헬퍼."""

from enum import StrEnum

from sqlalchemy import CheckConstraint, MetaData
from sqlalchemy.orm import DeclarativeBase

# 제약조건 이름을 고정해 두면 Alembic이 매번 같은 이름으로 마이그레이션을 만듭니다.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def enum_check(column: str, enum_cls: type[StrEnum], name: str | None = None) -> CheckConstraint:
    """문자열 컬럼에 허용 값 목록 CHECK 제약을 만듭니다.

    PostgreSQL 네이티브 ENUM 대신 VARCHAR + CHECK를 씁니다. 값 목록 다수가 아직 PROPOSED라
    바뀔 수 있는데, CHECK는 마이그레이션에서 제약 하나만 다시 만들면 되기 때문입니다.
    """
    values = ", ".join(f"'{member.value}'" for member in enum_cls)
    return CheckConstraint(f"{column} IN ({values})", name=name or f"{column}_allowed")
