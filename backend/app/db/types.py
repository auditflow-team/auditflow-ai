"""DB 전용 컬럼 타입."""

from sqlalchemy.types import UserDefinedType


class Vector(UserDefinedType):
    """pgvector의 VECTOR(n) 컬럼 정의용 타입 (값 변환·거리 연산은 하지 않음).

    마이그레이션·모델에는 컬럼 정의만 필요해서 새 라이브러리(pgvector Python 패키지) 없이 둡니다.
    검색 쿼리에서 벡터 연산이 필요하면 검색 담당(최윤지)이 구현 방식을 정합니다.
    """

    cache_ok = True

    def __init__(self, dim: int):
        self.dim = dim

    def get_col_spec(self, **kw) -> str:
        return f"VECTOR({self.dim})"
