"""v2 추출 결과 → 자동 검색 입력 문장(request_text). Python 규칙만 쓰고 LLM을 부르지 않습니다. PROPOSED (contracts §3.1).

담당: 유수환 영역 (최윤지 작성, 검토 필요). B0 검색과 Jev 라우팅은 이 문장을 그대로 받습니다 (app.search.evidence_service).

원칙 — **v2 분류 결과를 바꾸지 않습니다.** Action Item 개수·순서, 증빙 유형, 범위 칸(제품·Lot·변경번호), 담당 부서는
이 모듈의 입력일 뿐이고 출력에 없습니다. 이 모듈은 Action Item마다 문장 하나 또는 None만 돌려줍니다.

규칙
1. 업무가 하나면(부서 분리로 나뉜 건 포함) 요청 원문을 **그대로** 씁니다. 어미·조사·문장부호를 바꾸지 않습니다.
2. 업무가 여럿이면 각 업무의 description(v2 스키마: "요청 원문 중 이 항목에 해당하는 부분")이 가리키는 **원문 문장**을 씁니다.
   - description이 원문에 그대로 있으면 그 부분을 포함한 문장, 아니면 요청·질문 표현이 있는 원문 문장 중 가장 비슷한 문장
     (글자 2-gram F1, 충분히 비슷하고 하나로 정해질 때만).
   - 문장 앞의 연결어("그리고", "또한", "먼저", "다음으로", "마지막으로" 등)만 뺍니다.
   - v2가 그 업무의 범위 칸에 넣은 값(제품·Lot·변경번호)이 문장에 없으면 문장 앞에 붙입니다.
   - 그 업무의 description에 있는 식별자(문서번호 등, 예: "그 건의 조사 기록"의 DEV-2507-03)가 **요청 원문에 있고** 문장에 없으면
     범위 값 뒤에 붙입니다 (v2.1). 원문에 없는 값은 붙이지 않습니다.
3. 애매하면 만들지 않습니다(None). 문장을 찾지 못했거나, 서로 다른 업무가 같은 문장을 가리키면 그 업무들은 None입니다.
   고른 문장에 **자기 문장을 찾지 못한** 다른 업무의 description 내용이 대부분 들어 있어도(두 업무가 섞인 문장) None입니다.
   다른 업무가 따로 자기 문장을 찾았으면 섞인 문장으로 보지 않습니다 (v2.1 — 같은 식별자로 시작하는 연속 요청의 오판 방지).
   None이면 STEP 5 게이트가 자동 검색을 막고(REQUEST_TEXT_MISSING) 직원이 DRAFT에서 직접 적습니다 (fail-closed).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.action_items.identifiers import SCOPE_FIELDS, id_tokens, token_in

METHOD_VERSION = "request-text/v2.1-original-span-ids"
MAX_LENGTH = 2000  # app.api.action_items.REQUEST_TEXT_MAX_LENGTH와 같아야 함 (테스트로 확인)

# 문장 끝: 마침표·물음표·느낌표 뒤에 공백·끝이 올 때(v1.4 같은 숫자 속 점은 끝이 아님) 또는 줄바꿈
_SENTENCE = re.compile(r"(?s).+?(?:[.?!。？！]+(?=\s|$)|(?=\n)|$)")
_LEADING_CONNECTOR = re.compile(r"^(?:그리고|또한|또|추가로|아울러|그다음|그 다음|다음으로|먼저|마지막으로|끝으로)[\s,]+")
FUZZY_MIN = 0.5  # description과 원문 문장의 최소 유사도 (글자 2-gram F1)
FUZZY_MARGIN = 0.1  # 1등과 2등 문장의 최소 차이 (하나로 정해질 때만 씀)
OTHER_UNIT_COVERAGE = 0.6  # 고른 문장이 다른 업무의 description 2-gram을 이만큼 담으면 두 업무가 섞인 문장 → 만들지 않음
# 요청·질문 표현. 이것이 없는 문장(예: "… 건입니다.")은 업무 문장으로 고르지 않음 (비슷한 문장으로 찾을 때만)
_REQUEST_CUE = re.compile(r"주세요|줘|가져와|보여|찾아|제출|필요|알려|설명|비교|부탁|확인해|\?|나요|인가요|습니까|까요|는지")


@dataclass(frozen=True)
class RequestText:
    text: str | None
    reason: str  # ORIGINAL_SINGLE | ORIGINAL_SPAN | FUZZY_SPAN | UNRESOLVED | SHARED_SENTENCE | TOO_LONG | EMPTY


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def _sentences(text: str) -> list[tuple[int, int]]:
    """(시작, 끝) 원문 위치. 공백만 있는 조각은 뺍니다."""
    out = []
    for m in _SENTENCE.finditer(text):
        s, e = m.span()
        if text[s:e].strip():
            while text[s].isspace():
                s += 1
            while e > s and text[e - 1].isspace():
                e -= 1
            out.append((s, e))
    return out


def _locate(desc: str, text: str, spans: list[tuple[int, int]]) -> tuple[list[int], str]:
    """description → 원문 문장 번호들. 못 찾으면 []."""
    nd = _norm(desc)
    if not nd:
        return [], "UNRESOLVED"
    # 공백을 무시하고 원문 안에서 description 위치를 찾음 (원문 글자 위치로 되돌림)
    chars = [(i, c) for i, c in enumerate(text) if not c.isspace()]
    flat = "".join(c for _, c in chars)
    k = flat.find(nd)
    if k >= 0:
        start, end = chars[k][0], chars[k + len(nd) - 1][0] + 1
        hit = [i for i, (s, e) in enumerate(spans) if s < end and e > start]
        if hit:
            return hit, "ORIGINAL_SPAN"
    scores = sorted(((_f1(nd, _norm(text[s:e])), i) for i, (s, e) in enumerate(spans) if _REQUEST_CUE.search(text[s:e])), reverse=True)
    if scores and scores[0][0] >= FUZZY_MIN and (len(scores) == 1 or scores[0][0] - scores[1][0] >= FUZZY_MARGIN):
        return [scores[0][1]], "FUZZY_SPAN"
    return [], "UNRESOLVED"


def _grams(s: str) -> set[str]:
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


def _coverage(part: str, whole: str) -> float:
    """part의 2-gram 중 whole에 있는 비율."""
    g = _grams(part)
    return len(g & _grams(whole)) / len(g)


def _f1(desc: str, sentence: str) -> float:
    r, p = _coverage(desc, sentence), _coverage(sentence, desc)
    return 2 * p * r / (p + r) if p + r else 0.0


def _with_scope(sentence: str, scope: dict[str, str | None], description: str = "", raw_text: str = "") -> str:
    missing = [scope[f].strip() for f in SCOPE_FIELDS if scope.get(f) and scope[f].strip() and not token_in(scope[f].strip(), sentence)]
    for t in id_tokens(description):  # 지시어로 가리킨 대상의 식별자 — 원문에 있는 값만
        if token_in(t, raw_text) and not token_in(t, sentence) and not any(token_in(t, m) for m in missing):
            missing.append(t)
    return " ".join([*missing, sentence]) if missing else sentence


def build_request_texts(raw_text: str, items) -> list[RequestText]:
    """items: v2 ExtractedActionItem 목록(순서 그대로). 돌려주는 목록의 길이·순서는 items와 같습니다."""
    text = (raw_text or "").strip()
    if not items:
        return []
    if not text:
        return [RequestText(None, "EMPTY") for _ in items]
    # 업무 단위: v2의 부서 분리는 같은 LLM 항목을 나누므로 description이 같습니다 → 같은 업무
    units: dict[str, list[int]] = {}
    for idx, it in enumerate(items):
        units.setdefault(_norm(it.description) or f"#{idx}", []).append(idx)
    out: list[RequestText | None] = [None] * len(items)
    if len(units) == 1:
        rt = RequestText(text, "ORIGINAL_SINGLE") if len(text) <= MAX_LENGTH else RequestText(None, "TOO_LONG")
        return [rt for _ in items]
    spans = _sentences(text)
    located = {key: _locate(items[idxs[0]].description, text, spans) for key, idxs in units.items()}
    claims: dict[int, set[str]] = {}
    for key, (hit, _) in located.items():
        for i in hit:
            claims.setdefault(i, set()).add(key)
    for key, idxs in units.items():
        hit, how = located[key]
        if not hit:
            res = [RequestText(None, "UNRESOLVED")] * len(idxs)
        elif any(len(claims[i]) > 1 for i in hit) or any(
                _coverage(other, _norm(text[spans[hit[0]][0]:spans[hit[-1]][1]])) >= OTHER_UNIT_COVERAGE
                for other in units if other != key and not other.startswith("#") and not located[other][0]):
            res = [RequestText(None, "SHARED_SENTENCE")] * len(idxs)
        else:
            sentence = _LEADING_CONNECTOR.sub("", text[spans[hit[0]][0]:spans[hit[-1]][1]]).strip()
            res = []
            for i in idxs:  # 부서 분리된 건은 범위 칸이 같음 (v2가 같은 값을 넣음)
                s = _with_scope(sentence, {f: getattr(items[i], f) for f in SCOPE_FIELDS}, items[i].description, text)
                res.append(RequestText(s, how) if len(s) <= MAX_LENGTH else RequestText(None, "TOO_LONG"))
        for i, r in zip(idxs, res):
            out[i] = r
    return out  # type: ignore[return-value]
