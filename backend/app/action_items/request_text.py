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
3. 한 문장에 여러 업무가 함께 있으면(예: "A와 B를 보여 주세요") 업무별 **원문 구절**을 씁니다 (v2.2, ``CLAUSE_SPAN``).
   아래 조건을 **모두** 만족할 때만 만들고, 하나라도 어긋나면 그 문장의 업무들은 None입니다(``SHARED_SENTENCE``).
   - 그 문장을 가리키는 모든 업무의 description이 원문에 **글자 그대로**(공백만 무시) 있고, 한 문장 안에 있으며, 서로 겹치지 않음
   - 구절에 내용 글자가 4자 이상 있음
   - 구절 안의 제품·Lot·변경번호가 **그 업무의 범위 칸 값과 같음** (다른 업무의 식별자가 섞이지 않음)
   - 문장 앞에 붙일 범위 값은 요청 원문에 있는 값만 (원문에 없는 값이면 만들지 않음)
   - 업무 구절 **바깥**(예: "CHG-2507 건으로 A와 B를…"의 앞부분)에 있는 식별자는 결과 문장에 있어야 함
     (보통 그 업무의 범위 칸 값이 문장 앞에 붙어 채워짐). 빠지면 문맥을 잃으므로 만들지 않음
   구절에 요청·질문 표현이 없으면 같은 문장의 마지막 업무 구절 뒤에 남은 원문(예: "를 보여 주세요.")을 붙입니다.
   이때 앞의 조사 한 개(을·를·은·는·이·가·도)만 뺍니다. 원문에 없는 글자는 만들지 않습니다.
   쓴 원문 위치는 ``RequestText.spans``에 남깁니다 (요청 원문·description·METHOD_VERSION으로 다시 계산해도 같은 값).
   v2.2.1은 비연속 description의 공통 식별자 접두부와 업무 구절이 원문에서 각각 유일하고, 범위가 모두 같고, 구절 사이가 연결 조사와 공통 접두부의 반복 부분뿐일 때 원문 조각을 이어 복원합니다. 다른 주어나 모호한 구절은 거부합니다.
4. 애매하면 만들지 않습니다(None). 문장을 찾지 못했거나, 위 3의 조건이 맞지 않으면 None입니다.
   규칙 2로 고른 문장에 **다른 업무의 범위 값**이 있고 그 값이 이 업무의 범위 값과 다르면 None입니다 (v2.2, 식별자 혼입 방지).
   고른 문장에 **자기 문장을 찾지 못한** 다른 업무의 description 내용이 대부분 들어 있어도(두 업무가 섞인 문장) None입니다.
   다른 업무가 따로 자기 문장을 찾았으면 섞인 문장으로 보지 않습니다 (v2.1 — 같은 식별자로 시작하는 연속 요청의 오판 방지).
   None이면 STEP 5 게이트가 자동 검색을 막고(REQUEST_TEXT_MISSING) 직원이 DRAFT에서 직접 적습니다 (fail-closed).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.action_items.identifiers import SCOPE_FIELDS, field_tokens, id_tokens, token_in

METHOD_VERSION = "request-text/v2.2.3-context-safe"
MAX_LENGTH = 2000  # app.api.action_items.REQUEST_TEXT_MAX_LENGTH와 같아야 함 (테스트로 확인)

# 문장 끝: 마침표·물음표·느낌표 뒤에 공백·끝이 올 때(v1.4 같은 숫자 속 점은 끝이 아님) 또는 줄바꿈
_SENTENCE = re.compile(r"(?s).+?(?:[.?!。？！]+(?=\s|$)|(?=\n)|$)")
_LEADING_CONNECTOR = re.compile(r"^(?:그리고|또한|또|추가로|아울러|그다음|그 다음|다음으로|먼저|마지막으로|끝으로)[\s,]+")
FUZZY_MIN = 0.5  # description과 원문 문장의 최소 유사도 (글자 2-gram F1)
FUZZY_MARGIN = 0.1  # 1등과 2등 문장의 최소 차이 (하나로 정해질 때만 씀)
OTHER_UNIT_COVERAGE = 0.6  # 고른 문장이 다른 업무의 description 2-gram을 이만큼 담으면 두 업무가 섞인 문장 → 만들지 않음
# 요청·질문 표현. 이것이 없는 문장(예: "… 건입니다.")은 업무 문장으로 고르지 않음 (비슷한 문장으로 찾을 때만)
_REQUEST_CUE = re.compile(r"주세요|줘|가져와|보여|찾아|제출|필요|알려|설명|비교|부탁|확인해|\?|나요|인가요|습니까|까요|는지")
CLAUSE_MIN_CHARS = 4  # 구절의 최소 내용 글자 수 (공백·문장부호 제외)
_TAIL_PARTICLE = re.compile(r"^\s*(?:을|를|은|는|이|가|도)(?=\s|$)")  # 남은 원문 앞의 조사 한 개만 뺌
_CLAUSE_EDGE = re.compile(r"^[\s,，]+|[\s,，]+$")


@dataclass(frozen=True)
class RequestText:
    text: str | None
    reason: str  # ORIGINAL_SINGLE | ORIGINAL_SPAN | FUZZY_SPAN | CLAUSE_SPAN | UNRESOLVED | SHARED_SENTENCE | TOO_LONG | EMPTY
    spans: tuple[tuple[int, int], ...] = ()  # text에 쓴 요청 원문 위치 (범위 값 접두어 제외). None이면 비어 있음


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


def _exact(desc: str, text: str) -> tuple[int, int] | None:
    """description이 원문에 글자 그대로(공백만 무시) 있으면 그 원문 위치. 여러 번 나오면 하나로 정할 수 없어 None."""
    nd = _norm(desc)
    if not nd:
        return None
    chars = [(i, c) for i, c in enumerate(text) if not c.isspace()]
    flat = "".join(c for _, c in chars)
    k = flat.find(nd)
    if k < 0 or flat.find(nd, k + 1) >= 0:
        return None
    return chars[k][0], chars[k + len(nd) - 1][0] + 1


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


def _clause_texts(text: str, sentence: tuple[int, int], members: list[tuple[str, int]], units, items) -> dict[str, list[RequestText]] | None:
    """한 문장을 함께 가리키는 업무들의 업무별 원문 구절 (v2.2). 조건(모듈 설명 3)이 하나라도 어긋나면 None."""
    s_start, s_end = sentence
    located: list[tuple[int, int, str]] = []
    context = None
    originals = {key: _exact(items[units[key][0]].description, text) for key, _ in members}
    # If one exact description covers the whole sentence and the other is
    # its first coordinated clause, the remaining clause has a unique source.
    # Require identical Scope/codes and the same explicit identifiers in both
    # titles; retain two items rather than guessing that they should be merged.
    if len(members) == 2 and all(span is not None for span in originals.values()):
        keys = [key for key, _ in members]
        for parent, child in (keys, keys[::-1]):
            a, b = originals[parent], originals[child]
            if a[0] != b[0] or a[1] <= b[1] or a[1] != s_end:
                continue
            group = [items[i] for key in keys for i in units[key]]
            if len({tuple(getattr(it, f) for f in SCOPE_FIELDS) for it in group}) != 1:
                continue
            if len({tuple(sorted(it.evidence_type_codes)) for it in group}) != 1:
                continue
            identifiers = set(id_tokens(text[a[0]:a[1]]))
            if not identifiers or any(set(id_tokens(it.title)) != identifiers for it in group):
                continue
            link = re.match(r"\s*(?:과|와|및|그리고|[,，])\s*", text[b[1]:a[1]])
            if not link:
                continue
            remainder_start = b[1] + link.end()
            if len(re.sub(r"[\W_]+", "", text[remainder_start:a[1]])) < CLAUSE_MIN_CHARS:
                continue
            originals[parent] = (remainder_start, a[1])
            break
    if any(span is None for span in originals.values()):
        # Descriptions may copy a shared request suffix onto each object.
        # Strip only the identical literal suffix also present at sentence end;
        # every remaining core must have a unique, nonoverlapping source span.
        ending = re.compile(r"(?:도|를|을)?\s*(?:가져와|보여\s*주세요|보여줘|제출해\s*주세요|보내\s*주세요)[.!?]?\s*$")
        descriptions = {key: items[units[key][0]].description for key, _ in members}
        matches = {key: ending.search(desc) for key, desc in descriptions.items()}
        actual_tail = ending.search(text[s_start:s_end])
        if actual_tail and all(matches.values()) and all(
                _norm(m.group()) == _norm(actual_tail.group()) for m in matches.values()):
            cores = {key: desc[:matches[key].start()].strip() for key, desc in descriptions.items()}
            local = {key: _exact(core, text[s_start:s_end]) for key, core in cores.items()}
            if all(local.values()) and all(len(re.sub(r"[\W_]+", "", core)) >= CLAUSE_MIN_CHARS for core in cores.values()):
                ordered = sorted(local.values())
                if all(a[1] <= b[0] and re.fullmatch(r"\s*(?:과|와|및|그리고|[,，])\s*", text[s_start+a[1]:s_start+b[0]]) for a,b in zip(ordered,ordered[1:])):
                    originals = {key: (s_start+span[0],s_start+span[1]) for key,span in local.items()}
    if any(span is None for span in originals.values()):
        # A repeated shared subject may be noncontiguous in the original.
        # Reuse it only when all descriptions explicitly share that exact
        # identifier-bearing prefix, Scope agrees, and every suffix has a
        # unique original span. Never infer a missing subject or Scope.
        descriptions = {key: items[units[key][0]].description for key, _ in members}
        words = [desc.split() for desc in descriptions.values()]
        common = []
        for column in zip(*words):
            if len(set(column)) != 1:
                break
            common.append(column[0])
        prefix = " ".join(common)
        prefix_span = _exact(prefix, text) if prefix else None
        scopes = {tuple(getattr(items[i], f) for f in SCOPE_FIELDS) for key, _ in members for i in units[key]}
        if not prefix_span or not id_tokens(prefix) or len(scopes) != 1:
            return None
        if prefix_span[0] < s_start or prefix_span[1] > s_end:
            return None
        context = prefix_span
        for key, desc in descriptions.items():
            parts = desc.split(None, len(common))
            if len(parts) <= len(common):
                return None
            suffix = parts[-1]
            originals[key] = _exact(suffix, text)
    for key, _ in members:
        span = originals[key]
        if span is None or span[0] < s_start or span[1] > s_end:
            return None
        if context and span[0] < context[1]:
            return None
        located.append((span[0], span[1], key))
    located.sort()
    if context:
        if text[context[1]:located[0][0]].strip():
            return None
        prefix_text = _norm(text[context[0]:context[1]])
        for a, b in zip(located, located[1:]):
            gap = text[a[1]:b[0]]
            link = re.fullmatch(r"\s*(?:과|와|및|그리고|[,，])\s*(.*?)\s*", gap)
            if not link:
                return None
            remainder = _norm(link.group(1))
            if remainder and not prefix_text.endswith(remainder):
                return None
    if any(a[1] > b[0] for a, b in zip(located, located[1:])):  # 구절이 겹침
        return None
    tail_start = located[-1][1]
    tail = _TAIL_PARTICLE.sub("", text[tail_start:s_end]).strip()  # 마지막 업무 구절 뒤의 원문 (요청 표현)
    if not tail:
        # A shared request verb may be inside the last exact clause. Borrow
        # only a literal terminal request phrase, never content from that task.
        request_tail = re.search(r"(?:가져와|보여\s*주세요|보여줘|제출해\s*주세요|보내\s*주세요)[.!?]?\s*$", text[s_start:s_end])
        if request_tail:
            tail_start = s_start + request_tail.start()
            tail = text[tail_start:s_end].strip()
    tail_off = text.index(tail, tail_start) if tail else s_end
    # 업무 구절 바깥(공통 앞부분 등)의 식별자: 결과 문장에 없으면 문맥을 잃으므로 만들지 않음 (아래에서 확인)
    outside = "".join(ch if not any(a <= k < b for a, b, _ in located) else " "
                      for k, ch in enumerate(text[s_start:s_end], start=s_start))
    shared_ids = id_tokens(outside)
    out: dict[str, list[RequestText]] = {}
    for start, end, key in located:
        clause = _LEADING_CONNECTOR.sub("", _CLAUSE_EDGE.sub("", text[start:end]))
        if len(re.sub(r"[\W_]+", "", clause)) < CLAUSE_MIN_CHARS:
            return None
        c_start = text.index(clause, start)
        used = [(c_start, c_start + len(clause))]
        if context:
            clause = f"{text[context[0]:context[1]]} {clause}"
            used = [context, *used]
        res = []
        for i in units[key]:
            scope = {f: getattr(items[i], f) for f in SCOPE_FIELDS}
            # 다른 업무의 식별자가 섞이지 않음: 구절 속 범위 형식 식별자는 이 업무의 범위 값이어야 함
            for f in SCOPE_FIELDS:
                own = (scope[f] or "").strip().upper()
                if any(t != own for t in field_tokens(f, clause)):
                    return None
            # 범위 값 접두어는 요청 원문에 있는 값만
            if any(v and v.strip() and not token_in(v.strip(), text) for v in scope.values()):
                return None
            body, spans = clause, list(used)
            if not _REQUEST_CUE.search(clause) and tail and _REQUEST_CUE.search(tail):
                body, spans = f"{clause} {tail}", [*used, (tail_off, tail_off + len(tail))]
            s = _with_scope(body, scope, items[i].description, text)
            if any(not token_in(t, s) for t in shared_ids):  # 공통 식별자가 이 업무 문장에서 빠짐 → 애매
                return None
            res.append(RequestText(s, "CLAUSE_SPAN", tuple(spans)) if len(s) <= MAX_LENGTH else RequestText(None, "TOO_LONG"))
        out[key] = res
    return out


def _foreign_scope(sentence: str, idxs: list[int], units, items) -> bool:
    """고른 문장에 **다른 업무의 범위 값**(제품·Lot·변경번호)이 있고 그것이 이 업무의 값과 다르면 True (v2.2, 식별자 혼입 방지)."""
    mine = {f: {(getattr(items[i], f) or "").strip().upper() for i in idxs} for f in SCOPE_FIELDS}
    others = {f: {(getattr(items[i], f) or "").strip().upper() for k, ix in units.items() if ix != idxs for i in ix} - {""}
              for f in SCOPE_FIELDS}
    return any(t in others[f] and t not in mine[f] for f in SCOPE_FIELDS for t in field_tokens(f, sentence))


def _ambiguous_scope_context(text, item, items) -> bool:
    # A missing Scope is not automatically "unrestricted" when a preceding
    # same-type request establishes a scoped topic in this paragraph.
    codes = set(item.evidence_type_codes)
    position = _exact(item.description, text)
    if not codes or position is None:
        return False
    if re.search(r"범위\s*제한\s*없|(?:모든|전체)\s*(?:제품|Lot|로트|변경)", item.description, re.I):
        return False
    for field in SCOPE_FIELDS:
        if getattr(item, field) is not None:
            continue
        for prior in items:
            if set(prior.evidence_type_codes) != codes or not getattr(prior, field):
                continue
            before = _exact(prior.description, text)
            if before and before[1] <= position[0] and "\n\n" not in text[before[1]:position[0]]:
                if token_in(getattr(prior, field), text[:position[0]]):
                    return True
    return False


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
        rt = RequestText(text, "ORIGINAL_SINGLE", ((0, len(text)),)) if len(text) <= MAX_LENGTH else RequestText(None, "TOO_LONG")
        return [rt for _ in items]
    spans = _sentences(text)
    located = {key: _locate(items[idxs[0]].description, text, spans) for key, idxs in units.items()}
    claims: dict[int, set[str]] = {}
    for key, (hit, _) in located.items():
        for i in hit:
            claims.setdefault(i, set()).add(key)
    # v2.2: 한 문장을 여러 업무가 함께 가리키면 업무별 원문 구절을 시도 (각 업무가 그 한 문장만 가리킬 때)
    clause: dict[str, list[RequestText]] = {}
    for i, keys in claims.items():
        if len(keys) > 1 and all(located[k][0] == [i] for k in keys):
            got = _clause_texts(text, spans[i], [(k, i) for k in sorted(keys)], units, items)
            if got:
                clause.update(got)
    for key, idxs in units.items():
        hit, how = located[key]
        if key in clause:
            res = clause[key]
        elif not hit:
            res = [RequestText(None, "UNRESOLVED")] * len(idxs)
        elif any(len(claims[i]) > 1 for i in hit) or any(
                _coverage(other, _norm(text[spans[hit[0]][0]:spans[hit[-1]][1]])) >= OTHER_UNIT_COVERAGE
                for other in units if other != key and not other.startswith("#") and not located[other][0]) or \
                _foreign_scope(text[spans[hit[0]][0]:spans[hit[-1]][1]], idxs, units, items):
            res = [RequestText(None, "SHARED_SENTENCE")] * len(idxs)
        else:
            sentence = _LEADING_CONNECTOR.sub("", text[spans[hit[0]][0]:spans[hit[-1]][1]]).strip()
            res = []
            for i in idxs:  # 부서 분리된 건은 범위 칸이 같음 (v2가 같은 값을 넣음)
                s = _with_scope(sentence, {f: getattr(items[i], f) for f in SCOPE_FIELDS}, items[i].description, text)
                where = (text.index(sentence, spans[hit[0]][0]), text.index(sentence, spans[hit[0]][0]) + len(sentence))
                res.append(RequestText(s, how, (where,)) if len(s) <= MAX_LENGTH else RequestText(None, "TOO_LONG"))
        for i, r in zip(idxs, res):
            out[i] = r
    for i, item in enumerate(items):
        if out[i] is not None and out[i].text is not None and _ambiguous_scope_context(text, item, items):
            out[i] = RequestText(None, "SCOPE_CONTEXT_AMBIGUOUS")
    return out  # type: ignore[return-value]
