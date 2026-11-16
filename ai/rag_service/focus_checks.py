"""Document Focus v3 문장 단위 근거 검사 (결정적, 모델 호출 없음). 담당: 최윤지. SIMULATION / NOT FOR REGULATORY USE.

PROPOSED — 백업 브랜치 ``backup/gpt-document-focus-v3``. ``document_focus.validate_focus``가 요약 **문장마다** 그 문장에 연결된
근거 줄(+그 줄이 속한 표의 머리글 줄)만으로 아래를 검사합니다. 하나라도 실패하면 문서 전체 요약을 보여 주지 않습니다(보류).

- 숫자·날짜·식별자: 요약의 값이 근거에 **낱말 경계로** 있어야 함 (부분 문자열 아님 — '5'가 '2025' 안에서 통과하지 않음)
- 라벨 연결: 숫자 바로 앞 낱말이 질문에만 있고 근거에 없으면 차단(질문 라벨을 근거 값에 붙임), 앞 두 낱말 모두 근거에 없어도 차단
- 표 열 대조: 표 행의 오른쪽 숫자 칸과 머리글의 오른쪽 이름을 맞춰, 요약이 다른 열 이름에 값을 붙이면 차단
- 낱말 근거율: 문장의 내용어 중 근거·머리글·질문에 없는 것이 3개 이상이거나 70% 미만만 근거가 있으면 차단
  (2026-11-15 오프라인 분석: 요약 전체 글자 겹침으로는 덧붙인 문장이 희석돼 약 절반이 통과)
낱말 분리는 단순 규칙(조사·어미 떼기)이라 의미 판단을 대신하지 못합니다 — 요약 품질은 사람 검토가 별도로 필요합니다.
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from rag_service.answer import NUMBER_OR_CODE

NUMBER = re.compile(r"\d+(?:[.,:/\-–~·]\d+)*")
WORD = re.compile(r"[가-힣A-Za-z][가-힣A-Za-z%]*")
HEADER_WINDOW = 8
MAX_UNSUPPORTED_WORDS = 3
MIN_WORD_SUPPORT = 0.7
UNIT_TOKENS = {"%", "°C", "℃", "kg", "g", "mg", "min", "h", "RH", "ID", "/", "±", "|", "·"}
SUFFIXES = sorted({
    "은", "는", "이", "가", "을", "를", "의", "에", "에서", "에는", "로", "으로", "으로는", "로는", "과", "와", "도", "만",
    "이며", "이고", "였고", "였으며", "였습니다", "입니다", "합니다", "했습니다", "됐습니다", "되었습니다", "됩니다", "있습니다",
    "였다", "이다", "했다", "됐다", "되며", "되고", "하고", "하며", "라고", "부터", "까지", "보다", "처럼", "이라는", "라는",
    "으로써", "되어", "되었고", "됐고", "이었습니다", "이었고", "였음", "임", "함", "됨", "개", "건", "차",
    "하다고", "다고", "이라고", "하다", "이었다", "인데", "이므로", "므로", "해", "하여", "해서"}, key=len, reverse=True)
STOP = {"각각", "모두", "및", "등", "해당", "경우", "이후", "또한", "따라서", "그리고", "있음", "없음", "기록", "기재", "표시",
        "있다", "없다", "된다", "한다", "있으며",
        "확인", "불가", "문서"}


def _squash(t: str) -> str:
    return re.sub(r"\s+", "", t or "")


def stem(word: str) -> str:
    w = word
    for _ in range(2):
        for s in SUFFIXES:
            if w.endswith(s) and len(w) - len(s) >= 1:
                w = w[: -len(s)]
                break
        else:
            break
    if len(w) >= 2:
        return w
    return word if len(word) <= 2 else ""  # '추가'·'평가'는 그대로, '내였고'→'내'는 기능어로 제외


def content_words(text: str) -> list[str]:
    out = []
    for m in WORD.finditer(text or ""):
        s = stem(m.group(0))
        if len(s) >= 2 and s not in STOP and s not in SUFFIXES:
            out.append(s)
    return out


def header_line(line, lines):
    """그 줄 위로 같은 소제목 안 HEADER_WINDOW줄 이내의, 숫자 없는 비제목 줄 중 가장 가까운 줄 (표 머리글 후보). 없으면 None."""
    above = [ln for ln in lines if ln.section is line.section and line.line_no - HEADER_WINDOW <= ln.line_no < line.line_no]
    for ln in reversed(above):
        if not ln.heading and not re.search(r"\d", ln.text):
            return ln
    return None


def _cells(text: str) -> list[str]:
    return [c for c in text.split() if c not in UNIT_TOKENS]


def _is_value(cell: str) -> bool:
    return bool(re.fullmatch(r"[\d.,:–~\-·]+%?", cell)) and bool(re.search(r"\d", cell))


def column_map(row, header) -> dict[str, str]:
    """표 행의 오른쪽 끝 연속 숫자 칸 ↔ 머리글의 오른쪽 끝 이름 (오른쪽 정렬). 맞출 수 없으면 빈 dict."""
    if header is None:
        return {}
    cells, names = _cells(row.text), _cells(header.text)
    run = []
    for c in reversed(cells):
        if _is_value(c):
            run.append(c.rstrip("%"))
        else:
            break
    run.reverse()
    if len(run) < 2 or len(names) < len(run):
        return {}
    labels = [stem(n) or n for n in names[-len(run):]]
    return dict(zip(labels, run))


@dataclass(frozen=True)
class SentenceCheck:
    ok: bool
    reason: str | None = None
    detail: tuple = ()


def _whole_token(t: str, texts: list[str]) -> bool:
    pat = re.compile(r"(?<![0-9.])" + re.escape(t) + r"(?![0-9])")  # 앞 글자(T0·v4.0·S250806)는 허용, 앞 숫자는 불허
    return any(pat.search(x) for x in texts)


def check_sentence(sentence: str, evidence, lines, request_text: str) -> SentenceCheck:
    """요약 한 문장을 그 문장에 연결된 근거 줄(+표 머리글)만으로 검사."""
    headers = {h.line_no: h for h in (header_line(ln, lines) for ln in evidence) if h is not None}
    ev_text = [ln.text for ln in evidence]
    # v3.1: 근거 줄이 속한 소제목 이름도 근거 문맥으로 인정 (화면 출처로도 보여 주는 실제 구조 정보)
    support_texts = ev_text + [h.text for h in headers.values()] + sorted({ln.section.section_path for ln in evidence
                                                                           if ln.section.section_path})
    spaced, joined = " ".join(ev_text), "".join(ev_text)
    sup = _squash(" ".join(support_texts))
    req = _squash(request_text)
    # 1) 숫자·날짜·식별자 — 근거 줄에 낱말 경계로 (머리글 줄도 인정: '0주 4주 8주' 같은 열 이름 숫자)
    bad = [t for t in NUMBER_OR_CODE.findall(sentence) if not _whole_token(t, [spaced, joined, *[h.text for h in headers.values()]])]
    if bad:
        return SentenceCheck(False, "UNSUPPORTED_FACT", tuple(bad))
    # 2) 라벨 연결 · 3) 표 열 대조
    cmaps = {}
    for ln in evidence:
        h = header_line(ln, lines)
        for k, v in column_map(ln, h).items():
            cmaps.setdefault(k, set()).add(v)
    for m in NUMBER.finditer(sentence):
        before = re.split(r"[,.;:()\[\]\n]", sentence[max(0, m.start() - 16): m.start()])[-1]
        words = content_words(before)
        if not words:
            continue
        w1, w2 = words[-1], (words[-2] if len(words) > 1 else None)
        w1_ok, w2_ok = w1 in sup, bool(w2 and w2 in sup)
        if w1 in req and not w1_ok and not w2_ok:
            return SentenceCheck(False, "QUESTION_LABEL", (w1, m.group(0)))
        if not w1_ok and not w2_ok:
            return SentenceCheck(False, "UNSUPPORTED_LABEL", (w1, m.group(0)))
        if w1 in cmaps and m.group(0) not in cmaps[w1] and any(m.group(0) in vs for vs in cmaps.values()):
            return SentenceCheck(False, "COLUMN_MISMATCH", (w1, m.group(0)))
    # 4) 낱말 근거율 (문장 단위)
    words = content_words(sentence)
    if words:
        unsupported = [w for w in words if w not in sup and w not in req]
        if len(unsupported) >= MAX_UNSUPPORTED_WORDS or (len(words) - len(unsupported)) / len(words) < MIN_WORD_SUPPORT:
            return SentenceCheck(False, "LOW_SUPPORT", tuple(unsupported))
    return SentenceCheck(True)


__all__ = ["SentenceCheck", "check_sentence", "column_map", "content_words", "header_line", "stem"]
