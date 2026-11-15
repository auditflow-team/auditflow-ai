"""[EXPERIMENT ONLY — exp/focus-validator-v3x] v3 문장 검사 후보 x1·x2. 운영 검증기(`rag_service.focus_checks.check_sentence`,
`focus-validator-v3.1`)는 바꾸지 않습니다. 오프라인 비교에서만 운영 ``validate_focus``의 문장 검사 자리에 끼워 씁니다.

배경 (GPT v3 190건, 라벨 과차단 의심 8쌍 원문 대조 — 2026-11-15):
- 기능어·연결어를 낱말로 셈: G059 "그 **전에** 1)…", G094 "별표가 **붙어** 있습니다", G095 "**같은** 기록 구간에서"
- 질문 속성어의 형태 차이: G088#2 "현행본"(근거 "현행 개정"), G086 "지표값"(머리글 "지표"), G107 "날짜"(값이 날짜) + "채취한"(근거 "채취")
- 그러나 G088#1 "**이전** 개정본은 2026-01-01부터"는 현행본(v4.0)의 날짜를 '이전 개정본'으로 붙인 **의미 오류** → 계속 막아야 함
- G104 "양품·불량·잔량"(근거 사용·회수·폐기 / 라벨 없음) → 계속 막아야 함

x1: 기능어·연결어 제외 + 관형형 어미(-한·-된·-할) 떼기. 라벨·숫자·표 열·낱말 근거율 규칙은 운영과 같음.
x3: x2와 같고 값 종류 대조를 "날짜·일자"로만 (x2의 "시점" 과차단 수정).
x2: x1 + 라벨 규칙 재정의 — 숫자 앞 2낱말 중 **질문에만 있고 근거에 '닻'이 없는 낱말이 하나라도 있으면** QUESTION_LABEL.
    닻 = 근거·머리글·소제목 이름에 그대로 있음 / 끝 1~2자를 뗀 줄기(2자 이상)가 있음(현행본→현행, 지표값→지표) /
    값 종류 낱말이 값과 맞음(날짜·일자·일·시점 + 날짜 값). 숫자·날짜·식별자 낱말 경계, 표 열 대조, 근거 없는 서술 규칙은 그대로.
"""

from __future__ import annotations

from contextlib import contextmanager
from functools import partial
import re
from unittest import mock

from rag_service import document_focus as DF
from rag_service import focus_checks as FC
from rag_service.answer import NUMBER_OR_CODE

VARIANTS = ("x1", "x2", "x3")
VALUE_TYPE_WORDS = {"날짜", "일자"}  # (x3) 값 종류 대조는 이 둘만 — x2의 "시점"은 주차(0·2·4·8주)에도 쓰여 과차단 3건
FUNCTION_WORDS = {"전에", "후에", "때", "같은", "동안", "붙어", "있어", "위해", "통해", "따라", "대해", "관련해", "함께", "각각의"}
EXTRA_SUFFIXES = ("한", "된", "할")  # 관형형 (채취한→채취). 줄기가 2자 이상일 때만
DATE = re.compile(r"\d{4}-\d{2}-\d{2}|\d{4}\.\d{1,2}\.\d{1,2}")
DATE_TYPE_WORDS = {"날짜", "일자", "시점", "날", "일"}


def _stem_x(word: str) -> str:
    s = FC.stem(word)
    for suf in EXTRA_SUFFIXES:
        if s.endswith(suf) and len(s) - len(suf) >= 2:
            return s[: -len(suf)]
    return s


def words_x(text: str) -> list[str]:
    out = []
    for m in FC.WORD.finditer(text or ""):
        raw = m.group(0)
        if raw in FUNCTION_WORDS:
            continue
        s = _stem_x(raw)
        if len(s) >= 2 and s not in FC.STOP and s not in FC.SUFFIXES and s not in FUNCTION_WORDS:
            out.append(s)
    return out


def anchored(word: str, sup: str, value: str) -> bool:
    if word in sup:
        return True
    for cut in (1, 2):
        if len(word) - cut >= 2 and word[:-cut] in sup:
            return True
    return word in DATE_TYPE_WORDS and bool(DATE.fullmatch(value))


def check_sentence_x(sentence: str, evidence, lines, request_text: str, *, variant: str) -> FC.SentenceCheck:
    """운영 check_sentence와 같은 순서·같은 숫자/표 규칙, 낱말 분리와 (x2) 라벨 규칙만 다름."""
    headers = {h.line_no: h for h in (FC.header_line(ln, lines) for ln in evidence) if h is not None}
    ev_text = [ln.text for ln in evidence]
    support_texts = ev_text + [h.text for h in headers.values()] + sorted({ln.section.section_path for ln in evidence
                                                                           if ln.section.section_path})
    spaced, joined = " ".join(ev_text), "".join(ev_text)
    sup = FC._squash(" ".join(support_texts))
    req = FC._squash(request_text)
    bad = [t for t in NUMBER_OR_CODE.findall(sentence)
           if not FC._whole_token(t, [spaced, joined, *[h.text for h in headers.values()]])]
    if bad:
        return FC.SentenceCheck(False, "UNSUPPORTED_FACT", tuple(bad))
    cmaps = {}
    for ln in evidence:
        for k, v in FC.column_map(ln, FC.header_line(ln, lines)).items():
            cmaps.setdefault(k, set()).add(v)
    # (x2) 영문이 섞인 식별자 토큰(STB-0107-T0-01 등) 안의 숫자는 라벨 검사 대상이 아님 — 식별자 전체를 위에서 낱말 경계로 검증함
    code_spans = [m.span() for m in NUMBER_OR_CODE.finditer(sentence) if re.search(r"[A-Za-z]", m.group(0))]
    if variant in ("x2", "x3"):
        # (x2) 값 종류 대조: 바로 앞 낱말이 날짜 종류(날짜·일자·시점…)인데 값이 날짜가 아니면 차단 — 운영 검증기도 못 잡던 공백
        for m in NUMBER_OR_CODE.finditer(sentence):
            before = re.split(r"[,.;:()\[\]\n]", sentence[max(0, m.start() - 16): m.start()])[-1]
            win = words_x(before)
            type_words = VALUE_TYPE_WORDS if variant == "x3" else DATE_TYPE_WORDS
            if win and win[-1] in type_words and not DATE.fullmatch(m.group(0)):
                return FC.SentenceCheck(False, "VALUE_TYPE_MISMATCH", (win[-1], m.group(0)))
    for m in FC.NUMBER.finditer(sentence):
        if variant in ("x2", "x3") and any(a <= m.start() and m.end() <= b for a, b in code_spans):
            continue
        before = re.split(r"[,.;:()\[\]\n]", sentence[max(0, m.start() - 16): m.start()])[-1]
        win = words_x(before)[-2:]
        if not win:
            continue
        val = m.group(0)
        if variant in ("x2", "x3"):
            q_only = [w for w in win if w in req and not anchored(w, sup, val)]
            if q_only:
                return FC.SentenceCheck(False, "QUESTION_LABEL", (q_only[0], val))
            if not any(anchored(w, sup, val) for w in win):
                return FC.SentenceCheck(False, "UNSUPPORTED_LABEL", (win[-1], val))
        else:
            w1, w2 = win[-1], (win[-2] if len(win) > 1 else None)
            w1_ok, w2_ok = w1 in sup, bool(w2 and w2 in sup)
            if w1 in req and not w1_ok and not w2_ok:
                return FC.SentenceCheck(False, "QUESTION_LABEL", (w1, val))
            if not w1_ok and not w2_ok:
                return FC.SentenceCheck(False, "UNSUPPORTED_LABEL", (w1, val))
        w1 = win[-1]
        if w1 in cmaps and val not in cmaps[w1] and any(val in vs for vs in cmaps.values()):
            return FC.SentenceCheck(False, "COLUMN_MISMATCH", (w1, val))
    words = words_x(sentence)
    if words:
        unsupported = [w for w in words if w not in sup and w not in req]
        if len(unsupported) >= FC.MAX_UNSUPPORTED_WORDS or (len(words) - len(unsupported)) / len(words) < FC.MIN_WORD_SUPPORT:
            return FC.SentenceCheck(False, "LOW_SUPPORT", tuple(unsupported))
    return FC.SentenceCheck(True)


@contextmanager
def _checker(variant):
    if variant in (None, "v3.1"):
        yield
        return
    with mock.patch.object(DF, "check_sentence", partial(check_sentence_x, variant=variant)):
        yield


def validate_variant(raw, lines, pages, request_text: str, variant: str | None):
    """운영 ``validate_focus`` 그대로 + 문장 검사만 후보로 바꿈 (variant None/"v3.1" = 운영)."""
    with _checker(variant):
        return DF.validate_focus(raw, lines, pages, request_text)
