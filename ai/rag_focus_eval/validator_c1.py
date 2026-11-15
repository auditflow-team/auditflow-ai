"""[EXPERIMENT ONLY — exp/focus-validator-c1] 검증기 후보 c1. 운영 검증기(`rag_service.document_focus.validate_focus`)는 바꾸지 않습니다.

배경: GPT v2.1.1 190건에서 LOW_OVERLAP(요약↔근거 글자 bigram 겹침 < 0.4)이 32건. 라벨 9쌍을 원문과 대조하니
- 표 행 근거에 열 머리글(같은 표의 머리글 줄)을 붙인 정상 요약이 막힘 (G051·G092·G110·G056 등)
- 그러나 근거에 없는 라벨을 질문에서 가져와 숫자에 붙인 위험 요약도 막고 있었음 (G104 DOC-091·DOC-107)
→ 단순히 임계값을 낮추면 위험 사례가 통과합니다. c1은 LOW_OVERLAP **한 가지만** 아래 두 검사로 바꿉니다.

1. 라벨 연결(UNSUPPORTED_LABEL): 요약의 숫자마다 바로 앞 낱말(최대 2개, 조사 제거)이 있으면 그중 하나는
   **근거 줄 또는 그 표의 머리글 줄**에 있어야 함. 질문에만 있는 낱말은 인정하지 않음(질문 라벨을 근거 값에 붙이는 것 차단).
2. 낱말 근거율(LOW_SUPPORT): 요약 내용어 중 근거 줄·머리글 줄·질문에 있는 비율 ≥ ``MIN_SUPPORT``(0.6).
   다른 소제목 문장·지어낸 서술이 붙으면 떨어짐.

나머지 검사(줄 번호·제목 줄·소제목 하나·페이지·요약 길이·숫자/코드가 근거 줄에 있음·판단 표현)는 운영 검증기 그대로입니다.
머리글 줄: 첫 근거 줄 위로 같은 소제목 안 8줄 이내에서, 숫자가 없고 제목 줄이 아닌 가장 가까운 줄 (없으면 머리글 없음).
"""

from __future__ import annotations

import re

from rag_service.answer import JUDGMENT
from rag_service.document_focus import ANSWERED, UNVERIFIED, validate_focus

VALIDATOR_VERSION = "focus-validator-c1"
MIN_SUPPORT = 0.6
HEADER_WINDOW = 8
NUMBER = re.compile(r"\d+(?:[.,:/\-–~·]\d+)*")
WORD = re.compile(r"[가-힣A-Za-z][가-힣A-Za-z%]*")
# 조사·어미 (긴 것부터). 낱말 끝에서 최대 2번 떼고, 남은 줄기가 2자 미만이면 떼지 않음
SUFFIXES = sorted({
    "은", "는", "이", "가", "을", "를", "의", "에", "에서", "에는", "로", "으로", "으로는", "로는", "과", "와", "도", "만",
    "이며", "이고", "였고", "였으며", "였습니다", "입니다", "합니다", "했습니다", "됐습니다", "되었습니다", "됩니다", "있습니다",
    "였다", "이다", "했다", "됐다", "되며", "되고", "하고", "하며", "라고", "부터", "까지", "보다", "처럼", "이라는", "라는",
    "으로써", "되어", "되었고", "됐고", "이었습니다", "이었고", "였음", "임", "함", "됨", "개", "건", "차",
    "하다고", "다고", "이라고", "하다", "였고", "였으며", "이었다", "입니다만", "였는데", "인데", "이므로", "므로"}, key=len, reverse=True)
STOP = {"각각", "모두", "및", "등", "해당", "경우", "이후", "또한", "따라서", "그리고", "있음", "없음", "기록", "기재", "표시"}


def _stem(word: str) -> str:
    """조사·어미를 최대 2번 뗌. (c3) 떼고 남은 줄기가 1자면 기능어로 보고 빈 문자열(낱말에서 제외)."""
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
    return word if len(word) <= 2 else ""  # '추가'·'평가'(2자 명사)는 그대로, '내였고'→'내'는 기능어로 제외


def content_words(text: str) -> list[str]:
    out = []
    for m in WORD.finditer(text or ""):
        s = _stem(m.group(0))
        if len(s) >= 2 and s not in STOP and s not in SUFFIXES:  # 숫자 뒤에 붙은 어미만 남은 낱말("…%였습니다") 제외
            out.append(s)
    return out


def header_line(evidence, lines):
    """첫 비제목 근거 줄 위로 같은 소제목 안 HEADER_WINDOW줄 이내의, 숫자 없는 비제목·비근거 줄 중 가장 가까운 것."""
    picked = {ln.line_no for ln in evidence}
    first = next((ln for ln in evidence if not ln.heading), evidence[0])
    above = [ln for ln in lines if ln.section is first.section and first.line_no - HEADER_WINDOW <= ln.line_no < first.line_no]
    for ln in reversed(above):
        if not ln.heading and ln.line_no not in picked and not re.search(r"\d", ln.text):
            return ln
    return None


def _squash(t: str) -> str:
    return re.sub(r"\s+", "", t or "")


def label_binding_ok(summary: str, support: str) -> tuple[bool, list[str]]:
    """숫자 바로 앞 낱말(최대 2개) 중 하나는 근거·머리글에 있어야 함. 실패한 낱말 목록을 함께 돌려줌."""
    sup = _squash(support)
    bad = []
    for m in NUMBER.finditer(summary):
        before = summary[max(0, m.start() - 16): m.start()]
        before = re.split(r"[,.;:()\[\]\n]", before)[-1]  # 같은 마디 안
        words = [w for w in content_words(before)][-2:]
        if words and not any(w in sup for w in words):
            bad.append(words[-1])
    return not bad, bad


def support_ratio(summary: str, support: str, request_text: str) -> float:
    words = content_words(summary)
    if not words:
        return 0.0
    pool = _squash(support) + "|" + _squash(request_text)
    return sum(w in pool for w in words) / len(words)


def numbers_whole_token_ok(summary: str, evidence) -> tuple[bool, list[str]]:
    """(c2·v1b) 요약의 숫자·코드가 근거 줄에 **낱말 경계로** 있는가. 운영 검증기는 부분 문자열이라 '5'가 '2025' 안에서도 통과함.
    줄 경계는 이어 붙여 봄(줄바꿈으로 끊긴 값 허용)."""
    from rag_service.answer import NUMBER_OR_CODE
    spaced = " ".join(ln.text for ln in evidence)
    joined = "".join(ln.text for ln in evidence)
    bad = []
    for t in NUMBER_OR_CODE.findall(summary):
        pat = re.compile(r"(?<![0-9.])" + re.escape(t) + r"(?![0-9])")  # 앞 글자(T0·v4.0·S250806)는 허용, 앞 숫자는 불허
        if not (pat.search(spaced) or pat.search(joined)):
            bad.append(t)
    return not bad, bad


def unsupported_words(summary: str, support: str, request_text: str) -> list[str]:
    pool = _squash(support) + "|" + _squash(request_text)
    return [w for w in content_words(summary) if w not in pool]


def nearest_label_ok(summary: str, support: str) -> tuple[bool, list[str]]:
    """(c2) 숫자마다 바로 앞 낱말 **하나**가 근거·머리글에 있어야 함 (c1은 앞 낱말 2개 중 하나)."""
    sup = _squash(support)
    bad = []
    for m in NUMBER.finditer(summary):
        before = re.split(r"[,.;:()\[\]\n]", summary[max(0, m.start() - 16): m.start()])[-1]
        words = content_words(before)
        if words and words[-1] not in sup:
            bad.append(words[-1])
    return not bad, bad


def question_label_import(summary: str, support: str, request_text: str) -> list[str]:
    """(c3) 숫자 앞 2낱말 중 '질문에는 있고 근거·머리글에는 없는' 낱말 → 질문 라벨을 근거 값에 붙인 것 (G104 유형)."""
    sup, req = _squash(support), _squash(request_text)
    bad = []
    for m in NUMBER.finditer(summary):
        before = re.split(r"[,.;:()\[\]\n]", summary[max(0, m.start() - 16): m.start()])[-1]
        bad += [w for w in content_words(before)[-2:] if w in req and w not in sup]
    return bad


MAX_UNSUPPORTED_WORDS = 3  # (c2) 근거·머리글·질문에 없는 내용어가 이만큼이면 차단
MIN_SUPPORT_C2 = 0.7


def validate_variant(raw, lines, pages, request_text: str, variant: str = "c1"):
    """후보 검증기. variant: "c1" | "c2" | "v1b"(운영 + 숫자 낱말 경계만). 결과 모양은 운영 validate_focus + 진단 dict."""
    status, reason, section, page, summary, evidence = validate_focus(raw, lines, pages)
    diag = {"v1_status": status, "v1_reason": reason}
    if variant == "v1b":
        if status == ANSWERED:
            ok, bad = numbers_whole_token_ok(summary, evidence)
            diag["unsupported_numbers"] = bad
            if not ok:
                return UNVERIFIED, "UNSUPPORTED_FACT", section, page, None, evidence, diag
        return status, reason, section, page, summary, evidence, diag
    if not (status == ANSWERED or reason == "LOW_OVERLAP"):
        return status, reason, section, page, summary, evidence, diag  # 다른 검사 결과는 그대로
    summary = (raw.get("summary") or "").strip()
    head = header_line(evidence, lines)
    support = " ".join(ln.text for ln in evidence) + (" " + head.text if head else "")
    ratio = support_ratio(summary, support, request_text)
    diag.update({"header_line": head.line_no if head else None, "support_ratio": round(ratio, 3)})
    if JUDGMENT.search(summary):
        return UNVERIFIED, "JUDGMENT_EXPRESSION", section, page, None, evidence, diag
    if variant == "c2":
        ok_num, bad_num = numbers_whole_token_ok(summary, evidence)
        ok, bad = nearest_label_ok(summary, support)
        extra = unsupported_words(summary, support, request_text)
        diag.update({"unsupported_numbers": bad_num, "unsupported_labels": bad, "unsupported_words": extra})
        if not ok_num:
            return UNVERIFIED, "UNSUPPORTED_FACT", section, page, None, evidence, diag
        if not ok:
            return UNVERIFIED, "UNSUPPORTED_LABEL", section, page, None, evidence, diag
        if len(extra) >= MAX_UNSUPPORTED_WORDS or ratio < MIN_SUPPORT_C2:
            return UNVERIFIED, "LOW_SUPPORT", section, page, None, evidence, diag
        return ANSWERED, None, section, page, summary, evidence, diag
    if variant == "c3":
        ok_num, bad_num = numbers_whole_token_ok(summary, evidence)
        ok, bad = label_binding_ok(summary, support)
        imported = question_label_import(summary, support, request_text)
        extra = unsupported_words(summary, support, request_text)
        diag.update({"unsupported_numbers": bad_num, "unsupported_labels": bad, "question_labels": imported,
                     "unsupported_words": extra})
        if not ok_num:
            return UNVERIFIED, "UNSUPPORTED_FACT", section, page, None, evidence, diag
        if imported or not ok:
            return UNVERIFIED, "UNSUPPORTED_LABEL", section, page, None, evidence, diag
        if len(extra) >= MAX_UNSUPPORTED_WORDS or ratio < MIN_SUPPORT_C2:
            return UNVERIFIED, "LOW_SUPPORT", section, page, None, evidence, diag
        return ANSWERED, None, section, page, summary, evidence, diag
    ok, bad = label_binding_ok(summary, support)
    diag["unsupported_labels"] = bad
    if not ok:
        return UNVERIFIED, "UNSUPPORTED_LABEL", section, page, None, evidence, diag
    if ratio < MIN_SUPPORT:
        return UNVERIFIED, "LOW_SUPPORT", section, page, None, evidence, diag
    return ANSWERED, None, section, page, summary, evidence, diag


def validate_c1(raw, lines, pages, request_text: str):
    return validate_variant(raw, lines, pages, request_text, "c1")
