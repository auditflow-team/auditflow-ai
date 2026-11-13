"""Action Item 검증 게이트 — 확정과 자동 검색 전에 서버가 저장된 값만으로 다시 확인합니다. PROPOSED (contracts §3.1).

담당: 유수환 영역 (최윤지 작성, 검토 필요). 담당자 배정(app.action_items.assignment)은 바꾸지 않고, 확정 API가
배정 함수를 부르기 **전에** 이 검사를 실행합니다.

- 추출기 버전(v2·v3)과 상관없이 DB에 저장된 칸으로 판단합니다. LLM 검토 표시(review_flags)는 저장하지 않으므로 쓰지 않습니다.
- 등급
  · BLOCKING: 확정(또는 자동 검색)을 막습니다. 사람이 DRAFT에서 고쳐야 합니다.
  · WARNING : 막지 않지만 응답에 함께 돌려줍니다 (확인 권장).
  · INFO    : 상황 안내 (예: 모르는 형식의 Lot이지만 원문에 있음).
- 자동으로 값을 고치거나 다른 값을 고르지 않습니다.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.action_items.identifiers import SCOPE_FIELDS, family, field_tokens, split_multi, token_in
from app.master_data import EVIDENCE_TYPES

BLOCKING, WARNING, INFO = "BLOCKING", "WARNING", "INFO"


@dataclass(frozen=True)
class GateFinding:
    code: str
    severity: str
    field: str | None
    message: str

    def as_dict(self) -> dict:
        return {"code": self.code, "severity": self.severity, "field": self.field, "message": self.message}


@dataclass(frozen=True)
class GateResult:
    findings: tuple[GateFinding, ...]

    @property
    def blocking(self) -> list[GateFinding]:
        return [f for f in self.findings if f.severity == BLOCKING]

    @property
    def ok(self) -> bool:
        return not self.blocking

    def by_severity(self, severity: str) -> list[dict]:
        return [f.as_dict() for f in self.findings if f.severity == severity]


def _codes_findings(codes) -> list[GateFinding]:
    codes = list(codes or [])
    out = []
    if not codes:
        out.append(GateFinding("EVIDENCE_TYPE_REQUIRED", BLOCKING, "evidence_type_codes",
                               "증빙 유형이 없습니다. 확정 전에 증빙 유형을 고르세요 (자동 배정하지 않음)"))
    unknown = [c for c in codes if c not in EVIDENCE_TYPES]
    if unknown:
        out.append(GateFinding("UNKNOWN_EVIDENCE_CODE", BLOCKING, "evidence_type_codes", f"마스터 데이터에 없는 증빙 코드: {unknown}"))
    return out


def _scope_value_findings(item) -> list[GateFinding]:
    out = []
    for f in SCOPE_FIELDS:
        value = getattr(item, f, None)
        if value is None:
            continue
        if not value.strip():
            out.append(GateFinding("SCOPE_VALUE_BLANK", BLOCKING, f, f"{f}가 공백입니다. 값을 넣거나 비워 두세요"))
            continue
        parts = split_multi(value)
        if len(parts) > 1:
            out.append(GateFinding("SCOPE_MULTI_VALUE", BLOCKING, f,
                                   f"{f}에 값이 여러 개입니다 ({value}). 한 칸에는 하나만 — Action Item을 나누거나 비워 두세요"))
            continue
        fam = family(value)
        if fam == "DOCUMENT":
            out.append(GateFinding("SCOPE_FIELD_FORMAT", BLOCKING, f, f"{value}는 문서·자재 번호 형식이라 {f}에 넣을 수 없습니다"))
        elif fam is not None and fam != f:
            out.append(GateFinding("SCOPE_FIELD_FORMAT", BLOCKING, f, f"{value}는 {fam} 형식입니다. 맞는 칸으로 옮기세요"))
        elif fam is None:
            out.append(GateFinding("SCOPE_FORMAT_UNKNOWN", INFO, f, f"{value}는 등록된 형식이 아닙니다 (값은 그대로 사용)"))
    return out


def _request_text_findings(item, *, for_search: bool) -> list[GateFinding]:
    text = getattr(item, "request_text", None)
    if text is None or not text.strip():
        if for_search:
            return [GateFinding("REQUEST_TEXT_MISSING", BLOCKING, "request_text",
                                "request_text가 없어 자동 검색을 할 수 없습니다 (기존 Action Item 또는 수정으로 비워진 경우)")]
        return []
    out = []
    for f in SCOPE_FIELDS:
        value = getattr(item, f, None)
        tokens = field_tokens(f, text)
        others = [t for t in tokens if value is None or t != value.strip().upper()]
        if value is not None and others:
            out.append(GateFinding("REQUEST_TEXT_SCOPE_MISMATCH", BLOCKING, f,
                                   f"request_text의 {', '.join(others)}와 {f} {value}가 다릅니다. 둘 중 하나를 고치세요"))
        elif value is None and len(tokens) > 1:
            out.append(GateFinding("REQUEST_TEXT_MULTI_VALUE", BLOCKING if for_search else WARNING, f,
                                   f"request_text에 {f} 후보가 여러 개({', '.join(tokens)})인데 {f}는 비어 있습니다 — "
                                   "자동 검색이 범위를 좁히지 못합니다. Action Item을 나누세요"))
        elif value is None and len(tokens) == 1:
            out.append(GateFinding("REQUEST_TEXT_SCOPE_UNLINKED", BLOCKING if for_search else WARNING, f,
                                   f"request_text에 {tokens[0]}가 있는데 {f}는 비어 있습니다. 범위 칸을 채우거나 request_text를 고치세요"))
        if value is not None and value.strip() and not token_in(value.strip(), text) and not others:
            out.append(GateFinding("SCOPE_NOT_IN_REQUEST_TEXT", INFO, f, f"{f} {value}가 request_text에 적혀 있지 않습니다"))
    return out


def check_confirmable(item) -> GateResult:
    """DRAFT → 확정 전 검사. 정상적인 기존·수동 Action Item(유형 있음, 형식 맞음, request_text 없음)은 막지 않습니다."""
    return GateResult(tuple(_codes_findings(item.evidence_type_codes) + _scope_value_findings(item)
                            + _request_text_findings(item, for_search=False)))


def check_searchable(item) -> GateResult:
    """자동 검색 전 검사: 확정 검사 + request_text 필수 + request_text·범위 일치 + 복수 값 차단."""
    return GateResult(tuple(_codes_findings(item.evidence_type_codes) + _scope_value_findings(item)
                            + _request_text_findings(item, for_search=True)))
