"""파서 오류. contracts §5-F: 해시 불일치·미파싱은 빈 리스트가 아니라 명시적 오류로 알립니다."""


class ParserError(Exception):
    """파서 오류의 공통 부모. 받는 쪽(Context Checker)은 종류와 상관없이 판정을 보류합니다."""


class DocumentNotParsedError(ParserError):
    """요청한 문서 버전의 파싱 결과가 저장돼 있지 않음 (처음이거나, 파일이 바뀐 뒤 다시 파싱하지 않음)."""


class DocumentHashMismatchError(ParserError):
    """요청 DocRef의 sha256이 실제 파일의 SHA-256과 다름."""

    def __init__(self, document_id: object, expected: str | None, actual: str):
        self.document_id, self.expected, self.actual = document_id, expected, actual
        super().__init__(f"문서 {document_id}의 해시가 다릅니다: 요청 {expected}, 실제 파일 {actual}")


class DocumentVersionMismatchError(ParserError):
    """해시는 같지만 요청 DocRef의 version이 파싱할 때 등록한 version과 다름."""


class DocumentFileNotFoundError(ParserError):
    """파싱할 때 등록한 원본 PDF 파일을 찾을 수 없음 (실제 해시를 확인할 수 없음)."""


class PdfParseError(ParserError):
    """PDF를 열거나 텍스트를 추출하지 못함."""
