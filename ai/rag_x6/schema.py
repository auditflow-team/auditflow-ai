"""X6 STEP 1 Document Profile schema (Pydantic). Frozen before the first API call (SCHEMA_VERSION).

- Identity fields come from the experiment DB (canonical metadata), never from the LLM.
- The LLM fills only ``LlmProfile``. Every claim carries evidence (page_number + exact_quote + evidence_type)
  or is marked UNKNOWN. No field expresses approval, version eligibility or submission suitability
  (those belong to the Rule Engine / QA; ADR-004, contracts §0).
- All fields are required (OpenAI Structured Outputs strict mode); "no value" is an empty list, never invented.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "x6-document-profile-v1"

EvidenceType = Literal["DIRECT", "REFERENCE", "LIMITATION"]
ClaimStatus = Literal["SUPPORTED", "UNKNOWN"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Evidence(_Strict):
    page_number: int = Field(description="PDF 물리 페이지 번호 (입력의 === PAGE n === 의 n)")
    exact_quote: str = Field(description="해당 페이지 원문에서 그대로 복사한 구절. 바꾸거나 요약하지 않는다")
    evidence_type: EvidenceType = Field(
        description="DIRECT: 이 문서가 그 사실을 직접 기록 / REFERENCE: 다른 업무·문서를 언급·참조만 함 / "
                    "LIMITATION: 원문이 스스로 밝힌 범위 한계")


class Claim(_Strict):
    statement: str = Field(description="원문 근거로 확인되는 내용을 짧게 서술. 원문에 없는 판단을 덧붙이지 않는다")
    status: ClaimStatus = Field(description="근거 인용문이 있으면 SUPPORTED, 원문으로 확정할 수 없으면 UNKNOWN")
    evidence: list[Evidence] = Field(description="SUPPORTED이면 1개 이상. UNKNOWN이면 빈 목록 가능")


class LlmProfile(_Strict):
    primary_purpose: Claim = Field(description="문서의 주된 목적 (원문이 밝힌 목적)")
    primary_evidence_role: Claim = Field(
        description="이 문서가 주로 무엇을 기록·증빙하는 문서인지 (예: 절차 정의, 특정 활동의 이행 기록). "
                    "승인 여부·제출 적격성 판단이 아님")
    directly_supported_facts: list[Claim] = Field(description="원문이 직접 기록한 사실. 근거는 DIRECT")
    referenced_topics: list[Claim] = Field(description="언급·참조만 하는 다른 업무·문서. 근거는 REFERENCE")
    explicit_limitations: list[Claim] = Field(description="원문이 명시한 증빙 범위의 한계. 근거는 LIMITATION")
    unknowns: list[str] = Field(description="이 문서만으로 확인할 수 없는 사항 (질문 형태로, 답을 추측하지 않음)")


class DocumentIdentity(_Strict):
    """Canonical metadata from the experiment DB (read-only)."""

    document_id: str
    doc_key: str
    document_number: str
    document_title: str
    document_type: str
    version: str
    source_sha256: str
    page_count: int
