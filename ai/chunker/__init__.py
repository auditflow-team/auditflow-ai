"""청커 (담당: 최윤지). pdf_parser가 돌려준 페이지(list[ParsedPage])를 검색 청크로 나눕니다.

- fixed_size_chunks: 글자 수로만 자르는 비교 기준선
- structure_chunks: 절 제목·표·문단 경계를 지키는 방식

임베딩·검색은 이 모듈에서 하지 않습니다. 결과 필드는 DB document_chunks와 같은 이름입니다.
"""

from chunker.document import ChunkingError
from chunker.fixed import fixed_size_chunks
from chunker.models import Chunk
from chunker.structure import heading_of, structure_chunks

__all__ = ["Chunk", "ChunkingError", "fixed_size_chunks", "heading_of", "structure_chunks"]
