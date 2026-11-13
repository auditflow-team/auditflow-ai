"""범위 식별자(제품·Lot·변경번호) 형식 규칙 — 추출 v3 후처리와 Action Item 검증 게이트가 함께 씁니다.

담당: 유수환 영역 (최윤지 작성, 검토 필요). 원래 app.action_items.extraction_v3 안에 있던 함수를 옮긴 것입니다 (동작 같음).

형식 근거: backend/dummy_data 문서목록 109건 — 제품 P-01·P-02, Lot L-24xx~L-26xx, 변경 CHG-24xx~CHG-26xx, 문서번호 접두어
SOP·DEV·VR·VP·STB·CHG(접미어 포함)·CAPA·MBR·QI·RM·TRN·EQ·SAMPLE·LOG·EMAIL·RECON (+ Gold 질문의 SUP-).
모르는 형식(예: Lot B-2401)은 틀렸다고 보지 않습니다 — 다른 칸 형식이거나 문서번호 형식일 때만 잘못된 칸으로 봅니다.
"""

from __future__ import annotations

import re

SCOPE_FIELDS = ("product_code", "lot_code", "change_number")

FIELD_PATTERNS: dict[str, re.Pattern] = {
    "product_code": re.compile(r"^P-\d+$"),
    "lot_code": re.compile(r"^L-\d+$"),
    "change_number": re.compile(r"^CHG-\d+$"),
}
DOCUMENT_NUMBER_PREFIXES = (
    "DEV-", "CAPA-", "VR-", "VP-", "STB-", "SOP-", "MBR-", "QI-", "RM-", "TRN-", "EQ-", "SUP-",
    "SAMPLE-", "LOG-", "EMAIL-", "RECON-",
)  # fmt: skip
CHG_DOCUMENT_NUMBER = re.compile(r"^CHG-\d+-[A-Z0-9]+")  # 변경번호 + 문서 접미어 (예: CHG-2507-APP)
ID_TOKEN = re.compile(r"(?<![A-Za-z0-9-])([A-Za-z]{1,8}(?:-[A-Za-z0-9]+)+)(?![A-Za-z0-9-])")
MULTI_SEP = re.compile(r"\s*(?:,|/|·|및|와|과|and|&)\s*", re.IGNORECASE)
# "Lot B-2401과 B-2402", "로트 L-2507, L-2508" — Lot이라고 적힌 뒤 이어지는 식별자들 (모르는 형식의 Lot도 찾기 위함)
LOT_PHRASE = re.compile(
    r"(?:lot|로트)\s*((?:[A-Za-z]{1,8}-[A-Za-z0-9]+)(?:\s*(?:,|/|·|및|와|과|and|&)\s*[A-Za-z]{1,8}-[A-Za-z0-9]+)*)", re.IGNORECASE
)


def id_tokens(text: str | None) -> list[str]:
    return [m.upper() for m in ID_TOKEN.findall(text or "")]


def token_in(value: str, text: str | None) -> bool:
    """식별자가 문장에 **토큰 단위로** 있는지 (대소문자 무시). 'CHG-25'는 'CHG-2507'에 없음."""
    pat = re.compile(r"(?<![A-Za-z0-9-])" + re.escape(value) + r"(?![A-Za-z0-9-])", re.IGNORECASE)
    return pat.search(text or "") is not None


def family(value: str) -> str | None:
    """값이 어느 칸 형식인지. 문서번호 형식이면 'DOCUMENT'. 모르면 None."""
    v = value.strip().upper()
    if v.startswith(DOCUMENT_NUMBER_PREFIXES) or CHG_DOCUMENT_NUMBER.match(v):
        return "DOCUMENT"
    for f, pat in FIELD_PATTERNS.items():
        if pat.match(v):
            return f
    return None


def split_multi(value: str) -> list[str]:
    parts = [p.strip().upper() for p in MULTI_SEP.split(value) if p and p.strip()]
    return parts if len(parts) > 1 else [value.strip().upper()]


def lot_tokens(text: str | None) -> list[str]:
    """문장에서 Lot으로 보이는 식별자: L-… 형식 + 'Lot'/'로트' 뒤에 이어 적힌 식별자. 순서 유지, 중복 제거."""
    out = [t for t in id_tokens(text) if family(t) == "lot_code"]
    for m in LOT_PHRASE.finditer(text or ""):
        out += id_tokens(m.group(1))
    return list(dict.fromkeys(t for t in out if family(t) in (None, "lot_code")))


def field_tokens(field: str, text: str | None) -> list[str]:
    """문장 안에서 그 칸 형식으로 보이는 식별자 (Lot은 lot_tokens 규칙)."""
    if field == "lot_code":
        return lot_tokens(text)
    return list(dict.fromkeys(t for t in id_tokens(text) if family(t) == field))
