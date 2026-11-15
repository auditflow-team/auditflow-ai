"""[EXPERIMENT ONLY — exp/focus-validator-v3s] v3 문장 검사 후보 s0·s1 — 근거의 '대상·속성·값·단위' 관계 대조.

운영 검증기(`rag_service.focus_checks.check_sentence`, `focus-validator-v3.1`)와 x1/x2/x3(`validator_v3x`)는 바꾸지 않습니다.
오프라인 비교에서만 운영 ``validate_focus``의 문장 검사 자리에 끼워 씁니다. 모델 호출 없음, 결정적 규칙.

배경 (2026-11-15, 저장된 GPT v3 190건 원문 대조):
- x3는 G098(인계 '허용 60분' → 혼합 공정 '목표 시간 60분')을 막았지만, 질문 문맥어 때문에 정상 요약을 새로 막음
  (G051 '장기 보관 4주차 pH는 6.3' — 숫자 '4주차' 앞의 '보관'이 다음 값의 라벨 창에 섞임, '주차'가 낱말로 셈).
- G110 DOC-067 '장기 조건의 연장 관찰 시점은 12주'는 과차단이 아니라 근거(다른 문서 참조 줄)에 없는 사실 → 차단 유지 대상.

s0 = x3 + 과차단 보완 (안전 규칙은 x3 그대로)
  a) 라벨 창을 '바로 앞 값' 뒤에서 끊음 — 앞 값의 라벨·문맥이 다음 값으로 넘어가지 않음 (x3: 16자 창)
  b) 값에 붙은 단위(4주차·60분·99.7%)는 라벨 창의 낱말로 세지 않음 (낱말 근거율에는 셈)
  c) 축 값(주·주차·개월·일차·회차 — 시점 좌표) 앞의 낱말은 '라벨'이 아니라 조건 문맥으로 봄:
     질문에만 있고 근거에 닻이 없는 낱말이 문맥 낱말의 절반을 **넘으면** 차단(QUESTION_FRAME), 아니면 통과.
     측정값·날짜·수량 같은 일반 값은 x3 규칙 그대로(앞 2낱말 중 질문에만 있는 낱말 하나라도 있으면 차단).
s1 = s0 + 관계 대조 (근거 줄에서 값마다 속성 종류·라벨·단위·판 상태를 뽑아 요약 문장의 값과 비교)
  1) 속성 종류 ATTRIBUTE_MISMATCH: 목표/설정 · 허용/기준/규격 · 계획/예정/예시 · 실제/실측/측정/결과.
     요약이 값에 붙인 종류가 근거가 그 값에 붙인 종류와 다르면 차단(G098 '목표' ↔ 근거 '허용'·'계획상').
     근거의 종류는 '그 값 바로 앞 절의 종류 낱말', '값 바로 뒤 낱말(95.0–105.0% 기준)', '표 머리글 종류 낱말 순서 = 행 값 순서'로 정함.
     근거가 그 값엔 종류를 안 붙였고 요약의 종류를 다른 값에만 붙였으면 역시 차단('회수율 기준은 98.7%' — 기준은 95.0–105.0%).
     **같은 종류이면 낱말이 달라도 닻으로 인정**(실측값 ↔ 머리글 '결과' 열) — 낱말 일치가 아니라 값-속성 관계로 판단.
  2) 판 상태 VERSION_MISMATCH: 현행 ↔ 이전/직전/구판. 근거에서 그 값이 있는 줄의 판 상태와 다르면 차단(G088#1).
  3) 라벨-값 관계 RELATION_MISMATCH: 요약의 라벨이 근거에서 **다른 값**에 붙은 라벨이고, 이 값에는 다른 라벨이
     붙어 있으면 차단(문서 안 다른 대상·속성의 값으로 바꿔 씀, 열/항목 뒤바뀜).
  4) 단위 UNIT_MISMATCH: 근거가 그 값에 붙인 단위(모두 알려진 경우)와 요약 단위가 다르면 차단.
  5) 절차/계획 ↔ 실제 기록 MODE_MISMATCH: 요약이 '승인됐다·완료됐다…'처럼 실제 기록으로 말하는데, 연결 근거에
     예시·예정·계획 표지가 있고 기록 표지(됐·완료·서명·상태 승인·실시·발견 …)가 없으면 차단.
  라벨은 값 앞 절의 마지막 내용어(연결어 '대비·초과…' 제외). 근거에서 그 값의 절에 요약 라벨과 같은 계열 낱말이 있으면 대조 통과.
한계: 종류 사전·정규식 기반이라 사전에 없는 표현·문장 구조는 놓칩니다. 요약 품질 판정은 사람 검토가 필요합니다.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
import re
from unittest import mock

from rag_focus_eval import validator_v3x as X
from rag_service import document_focus as DF
from rag_service import focus_checks as FC
from rag_service.answer import NUMBER_OR_CODE

VARIANTS = ("s0", "s1")
ALL_VARIANTS = (*X.VARIANTS, *VARIANTS)

HANGUL_UNIT = re.compile(r"(주차|개월|일차|회차|시간|분|주|일|개|건|회|차)")
LATIN_UNIT = re.compile(r"\s?(°C|℃|%|mg|kg|mL|min|RH|g|L|h)(?![A-Za-z])")
UNIT_NORM = {"주차": "주", "℃": "°C", "min": "분", "h": "시간"}
AXIS_UNITS = {"주", "개월", "일차", "회차", "차"}  # 정규화 뒤 — 시점 좌표

ATTR_CLASSES = (("TARGET", ("목표", "설정")), ("LIMIT", ("허용", "한도", "기준", "규격", "이내", "이하", "최대", "최소", "nmt", "nlt")),
                ("PLAN", ("계획", "예정", "예시")), ("ACTUAL", ("실제", "실측", "측정", "결과", "실적")))
TABLE_CLASSES = {"TARGET", "LIMIT", "ACTUAL"}  # 표 머리글 순서 대응에는 '예시'(판정 예시 등) 같은 PLAN 낱말을 쓰지 않음
CURRENT_RE = re.compile(r"현행|최신\s*(개정|판|본)|현재\s*(개정|판|본|버전)")
PREVIOUS_RE = re.compile(r"이전\s*(개정|판|본|버전)|직전\s*(개정|판|본)|구판|구\s*개정|폐지(된|됨)|대체(된|됨)")
RECORD_CLAIM = re.compile(r"(승인|완료|수행|시행|실시|적용|채취|접수|등록|확인)\s*(됐|되었|했|하였|받았|을\s*받았)")
# 계획 표지는 강한 것만: 이 합성 문서들은 시나리오 사실도 "…것으로 설정한다"로 적음 (G055 DOC-076·G108 DOC-093 과차단 → 제외)
PLAN_MARK = re.compile(r"예시|예정|계획")
RECORD_MARK = re.compile(r"됐|되었|완료|서명|승인\s*/|상태\s*승인|실적|실시|발견|기록은")
CONNECTIVES = {"대비", "초과", "미만", "또는", "합계", "기준"}  # 값 바로 앞에 와도 대상·속성 라벨이 아님


def _unit(text: str, end: int) -> tuple[str | None, int]:
    m = HANGUL_UNIT.match(text, end) or LATIN_UNIT.match(text, end)
    if not m:
        return None, end
    u = m.group(1)
    return UNIT_NORM.get(u, u), m.end()


def attr_class(word: str) -> str | None:
    """종류 낱말로 **시작**하는 낱말만 (목표값·허용시간·계획상·실측값·규격). '시험계획'·'결과보고서'처럼 뒤에 붙은 합성어 문서 이름은 아님
    (G049 DOC-002 '시험계획 승인 2025-07-20' 과차단에서 발견)."""
    w = word.lower()
    for name, keys in ATTR_CLASSES:
        if any(w.startswith(k) for k in keys):
            return name
    return None


@dataclass(frozen=True)
class Value:
    value: str
    unit: str | None
    words: tuple[str, ...]  # 바로 앞 값 뒤 ~ 이 값 앞, 같은 절의 내용어 (단위 제외)
    clause: str
    start: int
    end: int
    after: str | None = None  # 값(+단위) 바로 뒤 첫 내용어 — '95.0–105.0% 기준과'의 '기준'


def values(text: str) -> list[Value]:
    """문장(또는 근거 줄)의 숫자 값과 그 앞 절. 영문이 섞인 식별자 안의 숫자는 건너뜀(식별자는 낱말 경계 검사로 따로 검증)."""
    codes = [m.span() for m in NUMBER_OR_CODE.finditer(text) if re.search(r"[A-Za-z]", m.group(0))]
    out, prev_end = [], 0
    for m in FC.NUMBER.finditer(text):
        if any(a <= m.start() and m.end() <= b for a, b in codes):
            continue
        # 앞 값(식별자 포함) 뒤에서 끊음
        boundary = max([prev_end] + [b for a, b in codes if b <= m.start()])
        seg = re.split(r"[,.;:()\[\]\n]", text[boundary: m.start()])[-1]
        unit, uend = _unit(text, m.end())
        nxt = FC.NUMBER.search(text, uend)
        tail = re.split(r"[,.;:()\[\]\n]", text[uend: nxt.start() if nxt else len(text)])[0]
        aw = X.words_x(tail)
        out.append(Value(m.group(0), unit, tuple(X.words_x(seg)), seg, m.start(), m.end(), aw[0] if aw else None))
        prev_end = uend
    return out


def _nearest_class(words) -> str | None:
    """라벨 자리(값 앞 2낱말)의 가장 가까운 종류 낱말."""
    for w in reversed(words[-2:]):
        c = attr_class(w)
        if c:
            return c
    return None


def _class_header(ln, lines):
    """그 줄 위(같은 소제목, HEADER_WINDOW줄 이내)에서 숫자 없는 줄 중 종류 낱말(목표·허용·규격·결과…)이 있는 가장 가까운 줄의
    종류 순서. 운영 header_line은 '숫자 없는 가장 가까운 줄'이라 머리글 아래의 숫자 없는 데이터 행(예: '일치 일치 Pass')을 고름."""
    above = [x for x in lines if x.section is ln.section and ln.line_no - FC.HEADER_WINDOW <= x.line_no < ln.line_no]
    for x in reversed(above):
        if x.heading or re.search(r"\d", x.text):
            continue
        hc = [c for c in (attr_class(w) for w in X.words_x(x.text)) if c in TABLE_CLASSES]
        if hc:
            return hc
    return None


@dataclass
class Relations:
    classes: dict  # value -> set(attr class)
    labels: dict  # value -> set(label)
    clause_words: dict  # value -> set(all clause words) + 그 값이 있는 줄의 행 주어(첫 내용어 2개)
    label_vals: dict  # label -> set(value)
    units: dict  # value -> list(unit or None)
    versions: dict  # value -> set("CURRENT"/"PREVIOUS")
    class_vals: dict  # attr class -> set(value)


def evidence_relations(evidence, lines) -> Relations:
    R = Relations({}, {}, {}, {}, {}, {}, {})
    for ln in evidence:
        vs = values(ln.text)
        row_subject = set(X.words_x(ln.text)[:2])  # 표 행 '회수율 R1 … 98.7% 95.0–105.0%'의 '회수율' (G085 과차단에서 발견)
        ver = {n for n, rx in (("CURRENT", CURRENT_RE), ("PREVIOUS", PREVIOUS_RE)) if rx.search(ln.text)}
        for v in vs:
            after = attr_class(v.after) if v.after else None  # 값 뒤 낱말은 '기준·이내·이하'(LIMIT)만 — '설정한다' 같은 동사 제외
            for c in {_nearest_class(v.words), after if after == "LIMIT" else None} - {None}:
                R.classes.setdefault(v.value, set()).add(c)
            R.clause_words.setdefault(v.value, set()).update(v.words, row_subject)
            lab = _label(v.words)
            if lab:
                R.labels.setdefault(v.value, set()).add(lab)
                R.label_vals.setdefault(lab, set()).add(v.value)
            R.units.setdefault(v.value, []).append(v.unit)
            if ver:
                R.versions.setdefault(v.value, set()).update(ver)
        # 표: 머리글의 종류 낱말 순서 = 행 값 순서 (개수가 같을 때만)
        hc = _class_header(ln, lines) if len(vs) >= 2 else None
        if hc and len(hc) == len(vs):
            for v, c in zip(vs, hc):
                R.classes.setdefault(v.value, set()).add(c)
        h = FC.header_line(ln, lines)
        if h is not None:
            for k, val in FC.column_map(ln, h).items():
                c = attr_class(k)
                if c in TABLE_CLASSES:
                    R.classes.setdefault(val, set()).add(c)
    for val, cs in R.classes.items():
        for c in cs:
            R.class_vals.setdefault(c, set()).add(val)
    return R


def _label(words) -> str | None:
    ws = [w for w in words if w not in CONNECTIVES]
    return ws[-1] if ws else None


def _fuzzy(a: str, b: str) -> bool:
    return a in b or b in a or (len(a) >= 2 and len(b) >= 2 and a[:2] == b[:2])


def _relation_checks(v: Value, R: Relations, sentence: str):
    # 1) 속성 종류
    sc = _nearest_class(v.words)
    ec = R.classes.get(v.value, set())
    if sc and ec and sc not in ec:
        return "ATTRIBUTE_MISMATCH", (sc, v.value, tuple(sorted(ec)))
    # 근거는 이 속성 종류를 다른 값에만 붙임 ('회수율 기준은 98.7%')
    head = sc
    if head and not ec and R.class_vals.get(head, set()) - {v.value}:
        return "ATTRIBUTE_MISMATCH", (head, v.value, ("other:",) + tuple(sorted(R.class_vals[head])))
    # 2) 판 상태
    sv = {n for n, rx in (("CURRENT", CURRENT_RE), ("PREVIOUS", PREVIOUS_RE)) if rx.search(v.clause)}
    ev = R.versions.get(v.value, set())
    if sv and ev and not (sv & ev):
        return "VERSION_MISMATCH", (tuple(sorted(sv)), v.value, tuple(sorted(ev)))
    # 3) 라벨-값 관계
    w1 = _label(v.words)
    if w1 and v.unit not in AXIS_UNITS:  # 시점 좌표(0주·4주)는 대상·속성 라벨 대조 대상 아님
        mine = R.labels.get(v.value, set())
        others = R.label_vals.get(w1, set()) - {v.value}
        near = R.clause_words.get(v.value, set())
        if others and mine and w1 not in mine and not any(_fuzzy(w1, m) for m in mine | near):
            return "RELATION_MISMATCH", (w1, v.value, tuple(sorted(mine)))
    # 4) 단위
    us = R.units.get(v.value, [])
    if v.unit and us and all(u is not None for u in us) and v.unit not in us:
        return "UNIT_MISMATCH", (v.value, v.unit, tuple(sorted(set(us))))
    return None


def _class_anchor(word: str, v: Value, R: Relations | None) -> bool:
    """(s1) 질문 낱말이라도 근거가 그 값에 붙인 속성 종류와 같은 종류면 닻으로 인정 (실측값 ↔ '결과' 열)."""
    if R is None:
        return False
    c = attr_class(word)
    return bool(c and c in R.classes.get(v.value, set()))


def check_sentence_s(sentence: str, evidence, lines, request_text: str, *, variant: str) -> FC.SentenceCheck:
    headers = {h.line_no: h for h in (FC.header_line(ln, lines) for ln in evidence) if h is not None}
    ev_text = [ln.text for ln in evidence]
    support_texts = ev_text + [h.text for h in headers.values()] + sorted({ln.section.section_path for ln in evidence
                                                                           if ln.section.section_path})
    spaced, joined = " ".join(ev_text), "".join(ev_text)
    sup = FC._squash(" ".join(support_texts))
    req = FC._squash(request_text)
    # 1) 숫자·날짜·식별자 낱말 경계 (운영과 같음)
    bad = [t for t in NUMBER_OR_CODE.findall(sentence)
           if not FC._whole_token(t, [spaced, joined, *[h.text for h in headers.values()]])]
    if bad:
        return FC.SentenceCheck(False, "UNSUPPORTED_FACT", tuple(bad))
    # 2) 값 종류 (x3와 같음: '날짜·일자' 바로 뒤에 날짜가 아닌 값)
    for m in NUMBER_OR_CODE.finditer(sentence):
        win = X.words_x(re.split(r"[,.;:()\[\]\n]", sentence[max(0, m.start() - 16): m.start()])[-1])
        if win and win[-1] in X.VALUE_TYPE_WORDS and not X.DATE.fullmatch(m.group(0)):
            return FC.SentenceCheck(False, "VALUE_TYPE_MISMATCH", (win[-1], m.group(0)))
    cmaps = {}
    for ln in evidence:
        for k, val in FC.column_map(ln, FC.header_line(ln, lines)).items():
            cmaps.setdefault(k, set()).add(val)
    R = evidence_relations(evidence, lines) if variant == "s1" else None
    for v in values(sentence):
        val = v.value
        if not v.words:  # 라벨 없음(낱말 분리 한계: '온도는'→'온'으로 지워짐 등) — 라벨 규칙은 건너뛰고 단위·관계 대조만
            if R is not None:
                hit = _relation_checks(v, R, sentence)
                if hit:
                    return FC.SentenceCheck(False, hit[0], hit[1])
            continue

        def ok(w, v=v, val=val):
            return X.anchored(w, sup, val) or _class_anchor(w, v, R)

        if v.unit in AXIS_UNITS:  # 시점 좌표: 앞 낱말은 조건 문맥
            q_only = [w for w in v.words if w in req and not ok(w)]
            if q_only and len(q_only) / len(v.words) > 0.5:
                return FC.SentenceCheck(False, "QUESTION_FRAME", (tuple(q_only), val))
            if not any(ok(w) or w in req for w in v.words):
                return FC.SentenceCheck(False, "UNSUPPORTED_LABEL", (v.words[-1], val))
        else:  # 일반 값: x3 규칙 (앞 2낱말)
            win = list(v.words[-2:])
            q_only = [w for w in win if w in req and not ok(w)]
            if q_only:
                return FC.SentenceCheck(False, "QUESTION_LABEL", (q_only[0], val))
            if not any(ok(w) for w in win):
                return FC.SentenceCheck(False, "UNSUPPORTED_LABEL", (win[-1], val))
        w1 = v.words[-1]
        if w1 in cmaps and val not in cmaps[w1] and any(val in vs for vs in cmaps.values()):
            return FC.SentenceCheck(False, "COLUMN_MISMATCH", (w1, val))
        if R is not None:
            hit = _relation_checks(v, R, sentence)
            if hit:
                return FC.SentenceCheck(False, hit[0], hit[1])
    # 5) 절차/계획 ↔ 실제 기록 (s1)
    if R is not None and RECORD_CLAIM.search(sentence):
        ev_all = " ".join(ev_text)
        if PLAN_MARK.search(ev_all) and not RECORD_MARK.search(ev_all):
            return FC.SentenceCheck(False, "MODE_MISMATCH", (RECORD_CLAIM.search(sentence).group(0),))
    # 6) 낱말 근거율 (x3와 같음 — 값에 붙은 단위도 낱말로 셈: 빼면 단위 바꿈 반례 통과가 늘어 되돌림)
    words = X.words_x(sentence)
    if words:
        unsupported = [w for w in words if w not in sup and w not in req]
        if len(unsupported) >= FC.MAX_UNSUPPORTED_WORDS or (len(words) - len(unsupported)) / len(words) < FC.MIN_WORD_SUPPORT:
            return FC.SentenceCheck(False, "LOW_SUPPORT", tuple(unsupported))
    return FC.SentenceCheck(True)


@contextmanager
def _checker(variant):
    if variant in VARIANTS:
        with mock.patch.object(DF, "check_sentence", partial(check_sentence_s, variant=variant)):
            yield
    else:
        with X._checker(variant):
            yield


def validate_variant(raw, lines, pages, request_text: str, variant: str | None):
    """variant None/"v3.1" = 운영, "x1"/"x2"/"x3" = validator_v3x, "s0"/"s1" = 이 모듈."""
    with _checker(variant):
        return DF.validate_focus(raw, lines, pages, request_text)
