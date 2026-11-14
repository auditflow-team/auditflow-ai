"""request_text v3: Python 규칙(C0, app.action_items.request_text) + 공유 원문만 GPT로 나누기. PROPOSED (contracts §3.1, ADR-017).

담당: 유수환 영역 (최윤지 작성, 검토 필요). B0 검색과 Jev 라우팅은 이 문장을 그대로 받습니다.

원칙 — **추출 결과를 바꾸지 않습니다.** Action Item 개수·순서, 증빙 유형, 범위 칸, 담당 부서는 입력일 뿐입니다.
GPT는 검색어(request_text) 문장만 만들고, 규제 적합성·적격성·승인은 판단하지 않습니다 (contracts §0-3).

동작
1. C0(``build_request_texts``)를 먼저 씁니다. 단일 업무(원문 그대로)·서로 다른 원문 구간을 받은 항목은 C0 그대로입니다 (GPT 호출 없음).
2. 여러 Action Item이 **같은 request_text를 공유**하면(같은 문장에서 나온 업무들) 그 묶음만 GPT로 항목별 검색어를 나눕니다.
   C0가 같은 문장을 여러 업무가 가리킨다며 비운 항목(SHARED_SENTENCE·UNRESOLVED, 2건 이상)도 원문 전체를 공통 원문으로 묶어 넣습니다.
3. 부서 분리로 나온 형제 Action Item(같은 LLM 항목, ``source_item``이 같음)은 검색 대상이 같으므로 GPT 분리 대상에서 뺍니다.
   묶음에 형제만 있으면 GPT를 부르지 않고 C0 문장(원문)을 그대로 씁니다. 다른 업무와 섞여 있으면 대표 1건만 보내고 형제는 같은 문장을 받습니다.
4. GPT 출력 검증 (결정적, 정답 문서 정보 없음 — 규칙 v1.1):
   item_id 누락·중복·불일치 / 원문에 없는 식별자 / 원문에 없는 단어 / 내용 단어 2개 미만 /
   공통 원문 문장의 문서·일탈 번호(RM-·SUP-는 대상 속성이라 제외)가 그 항목 검색어에 하나도 없음 → 재생성.
   항목 자신의 범위 값(제품·Lot·변경번호)이 검색어에 없고 원문에 있으면 앞에 붙입니다 (C0와 같은 규칙).
5. 재생성은 1회(총 2회 시도). 그래도 실패하면 그 묶음은 C0로 돌아갑니다(fallback): 공유 문장이 있던 항목은 그 문장,
   C0가 비웠던 항목은 None(자동 검색 차단, 직원이 DRAFT에서 직접 입력 — fail-closed).

외부로 보내는 내용: 시스템 프롬프트 + 감사 요청문 원문 + 그 요청문에서 추출한 항목의 제목·증빙 유형 코드·범위 값.
사내 문서 본문·청크·검색 결과·문서 제목은 보내지 않습니다 (contracts §0-3).

진단 근거(합성 데이터 110문항 in-sample, 독립 검증 아님): ADR-017 배경 (진단 코드는 병합하지 않음, B2+r·V3). 프롬프트 문구는 진단 ``b2plus-request-text/v1``과
같습니다(sha256 845645…, 테스트로 고정).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field

from app.action_items.extraction import CODE_HINTS, StructuredLLM
from app.action_items.identifiers import SCOPE_FIELDS, family, id_tokens, token_in
from app.action_items.request_text import MAX_LENGTH, RequestText, build_request_texts
from app.master_data import EVIDENCE_TYPES

METHOD_VERSION = "request-text/v3-gpt-split-rule-v1.1"
PROMPT_VERSION = "request-text-split/v1"
MAX_ATTEMPTS = 2  # 첫 생성 + 재생성 1회
EXCLUDE_DOC_PREFIXES = ("RM-", "SUP-")  # 검증 규칙 v1.1: 원자재·공급업체 코드는 기록 번호가 아니라 대상의 속성
SHARED_FROM = ("SHARED_SENTENCE", "UNRESOLVED")

# GPT 경로 이유 코드 (C0 이유 코드 ORIGINAL_SINGLE·ORIGINAL_SPAN·FUZZY_SPAN·UNRESOLVED·SHARED_SENTENCE·TOO_LONG·EMPTY에 더해짐)
GPT_SPLIT = "GPT_SPLIT"
GPT_SPLIT_SCOPE_PREPENDED = "GPT_SPLIT_SCOPE_PREPENDED"
GPT_FALLBACK_C0 = "GPT_FALLBACK_C0"
GPT_FALLBACK_NONE = "GPT_FALLBACK_NONE"

SYSTEM_PROMPT = """너는 의료기기 감사 대응 시스템(합성 데이터 시뮬레이션)에서 Action Item별 문서 검색어(request_text)를 나누는 도우미다.
같은 감사 요청 문장에서 나온 여러 Action Item(target_items)이 지금 똑같은 검색어를 쓰고 있다. 각 Action Item이 자기 증빙 자료를 찾을 수 있게 검색어를 나눈다.
Action Item 자체(개수·제목·증빙 유형·범위)는 바꾸지 않는다. 검색어만 만든다.

규칙:
1. target_items의 item_id마다 request_text를 하나씩 만든다. 모든 item_id를 한 번씩만 돌려준다.
2. 각 request_text는 그 Action Item의 증빙 요구사항(title과 증빙 유형이 가리키는 자료나 질문)을 다른 항목과 구별되게 담는다.
3. 다른 Action Item의 독립적인 증빙 요구사항(다른 자료 이름·다른 질문)은 넣지 않는다.
4. 원문에서 그 항목에 해당하는 제품·Lot·일탈번호·변경번호·문서번호를 빠뜨리지 않는다.
5. 여러 항목에 함께 걸리는 공통 문맥(대상, 기간, 사건·조사 대상, 앞부분이 가리키는 대상)을 과도하게 생략하지 않는다.
   한 대상의 기록과 그 후속 자료를 나눌 때(예: "어떤 조사(번호) 기록과 후속 조치"), 후속 자료의 검색어에도 그 대상(번호·Lot 등)을 남긴다.
6. 검색어를 지나치게 짧게 줄이지 않는다. 원문 구간을 그대로 잘라 쓰고, 문장을 잇기 위해 조사·연결어만 바꿀 수 있다.
   원문 맨 앞의 표시(예: [요청])와 원문 끝의 요청 표현(예: 보여주세요, 가져와, 주세요)은 원문에 있으면 그대로 둔다.
7. 원문에 없는 사실·조건·식별자·날짜·문서 이름·단어를 추가하지 않는다. 증빙 유형 코드(영문 대문자 코드)를 넣지 않는다.
8. 질문 형태의 요청은 질문 형태를 유지한다. 문서의 적합성·승인·규정 적합성을 판단하는 말을 넣지 않는다.

증빙 유형 코드의 뜻 (항목을 구별하는 데만 쓴다):
""" + "\n".join(f"- {code}: {EVIDENCE_TYPES[code]} — {hint}" for code, hint in CODE_HINTS.items())


class SplitItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_id: str = Field(description="target_items의 item_id 그대로")
    request_text: str = Field(description="이 Action Item 하나만을 위한 문서 검색어 (원문 구간 사용)")


class SplitOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[SplitItem] = Field(description="target_items마다 하나")


@dataclass(frozen=True)
class RequestTextResult:
    texts: list[RequestText]  # items와 같은 길이·순서
    method: str = METHOD_VERSION
    prompt_version: str | None = None  # GPT를 불렀을 때만
    model: str | None = None  # GPT를 불렀을 때만
    gpt_calls: int = 0
    # 검증 실패로 C0로 돌아간 묶음: [{"items": [1, 2], "outcome": GPT_FALLBACK_C0|GPT_FALLBACK_NONE, "causes": [...]}]
    fallbacks: list[dict] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 검증 (진단 B2+r 검증 규칙 v1.1과 같은 동작)
# ---------------------------------------------------------------------------

PARTICLES = ("으로는", "에서는", "으로", "에서", "에게", "까지", "부터", "와", "과", "를", "을", "은", "는", "이", "가", "의", "도",
             "에", "로", "만")  # fmt: skip
ALLOWED_NEW = frozenset({"및", "그리고", "또는", "각각"})
TOKEN = re.compile(r"\[요청\]|[A-Za-z]+(?:-[A-Za-z0-9]+)+|[가-힣]+|[A-Za-z]+|\d+(?:[.,]\d+)*")


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "")


def novel_terms(text: str, raw: str) -> list[str]:
    """검색어 단어 중 원문(공백 무시)에 없는 단어. 끝의 조사 1개를 떼고도 없으면 새 단어로 봅니다."""
    nraw = _norm(raw)
    out = []
    for tok in TOKEN.findall(text or ""):
        if tok in nraw or tok in ALLOWED_NEW or tok in PARTICLES:  # 영문·번호 뒤에서 떨어진 조사(예: "CAPA를"의 "를")
            continue
        stems = [tok[: -len(p)] for p in PARTICLES if tok.endswith(p) and len(tok) > len(p)]
        if any(s and s in nraw for s in stems):
            continue
        out.append(tok)
    return list(dict.fromkeys(out))


def content_tokens(text: str) -> list[str]:
    return [t for t in TOKEN.findall(text or "") if t != "[요청]" and t not in ALLOWED_NEW]


def doc_ids(text: str) -> list[str]:
    """범위 칸이 아닌 문서·일탈 번호 (DEV-, CAPA-, VR- …). RM-·SUP-는 뺌 (규칙 v1.1)."""
    return [t for t in id_tokens(text) if family(t) == "DOCUMENT" and not t.upper().startswith(EXCLUDE_DOC_PREFIXES)]


def with_scope(text: str, item: dict, raw: str) -> tuple[str, list[str]]:
    """항목 자신의 범위 값이 검색어에 없고 원문에 있으면 앞에 붙임 (C0 _with_scope 규칙)."""
    missing = [item[f] for f in SCOPE_FIELDS if item.get(f) and not token_in(item[f], text) and token_in(item[f], raw)]
    return (" ".join([*missing, text]) if missing else text), missing


def check(raw: str, source_sentence: str, targets: list[dict], output: dict | None) -> tuple[dict, list[str]]:
    """GPT 출력 검사 → ({item_id: text(범위 보완 후)}, 문제 목록). 문제가 있으면 재생성·fallback 대상."""
    ids = [t["item_id"] for t in targets]
    got = (output or {}).get("items") or []
    got_ids = [g.get("item_id") if isinstance(g, dict) else None for g in got]
    if len(got_ids) != len(ids) or set(got_ids) != set(ids):  # 누락·중복·다른 id (None이 섞여도 비교 가능하게 set으로)
        return {}, [f"item_id 불일치: 기대 {ids}, 받은 {got_ids}"]
    texts, problems = {}, []
    by_id = {t["item_id"]: t for t in targets}
    sentence_docs = doc_ids(source_sentence)
    for g in got:
        iid, text = g["item_id"], (g.get("request_text") or "").strip()
        if not text:
            problems.append(f"{iid}: 빈 검색어")
            continue
        if len(text) > MAX_LENGTH:
            problems.append(f"{iid}: 너무 김")
            continue
        added = [t for t in id_tokens(text) if not token_in(t, raw)]
        if added:
            problems.append(f"{iid}: 원문에 없는 식별자 {added}")
        new = novel_terms(text, raw)
        if new:
            problems.append(f"{iid}: 원문에 없는 단어 {new}")
        text, _ = with_scope(text, by_id[iid], raw)
        if len(content_tokens(text)) < 2:
            problems.append(f"{iid}: 지나치게 짧음")
        if len(text) > MAX_LENGTH:
            problems.append(f"{iid}: 범위 값을 붙이면 너무 김")
        if sentence_docs and not any(token_in(d, text) for d in sentence_docs):
            problems.append(f"{iid}: 공통 원문 문장의 문서·일탈 번호 {sentence_docs}가 하나도 없음")
        texts[iid] = text
    return texts, problems


def user_message(raw: str, targets: list[dict], others: list[dict], problems: list[str] | None = None) -> str:
    msg = {"request_text_source": raw, "target_items": targets, "other_items_in_request": others}
    if problems:
        msg["previous_output_problems"] = problems
        msg["instruction"] = "이전 출력이 위 검사를 통과하지 못했다. 규칙을 지켜 target_items 전체의 검색어를 다시 만든다."
    return json.dumps(msg, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------------------
# 생성
# ---------------------------------------------------------------------------


def _groups(texts: list[tuple[str | None, str]]) -> list[list[int]]:
    """같은 (None이 아닌) 문장을 받은 항목 묶음 (0부터 센 위치). 2건 이상만."""
    by_text: dict[str, list[int]] = {}
    for i, (t, _) in enumerate(texts):
        if t is not None:
            by_text.setdefault(t, []).append(i)
    return [idx for idx in by_text.values() if len(idx) > 1]


def _sibling_key(item, i: int):
    s = getattr(item, "source_item", None)
    return ("src", s) if s is not None else ("pos", i)


def _call(llm: StructuredLLM, raw: str, targets: list[dict], others: list[dict], problems: list[str] | None) -> tuple[dict | None, str | None]:
    try:
        out = llm.parse(SYSTEM_PROMPT, user_message(raw, targets, others, problems), SplitOutput)
        # 다른 스키마의 응답(잘못 연결된 LLM 등)도 여기서 걸러 검증 실패로 처리
        data = SplitOutput.model_validate(out.model_dump() if isinstance(out, BaseModel) else out).model_dump()
    except Exception as exc:  # API·스키마 오류, LLM 사용 불가 — 요청 처리는 계속 (C0 fallback)
        return None, f"API/파싱 오류 {type(exc).__name__}"
    return data, None


def build_request_texts_v3(raw_text: str, items, llm: StructuredLLM) -> RequestTextResult:
    """items: 추출 결과(순서 그대로). 돌려주는 texts의 길이·순서는 items와 같습니다."""
    base = build_request_texts(raw_text, items)
    raw = (raw_text or "").strip()
    texts: list[tuple[str | None, str]] = [(rt.text, rt.reason) for rt in base]
    if len(items) < 2 or not raw:
        return RequestTextResult(texts=list(base))

    widened: set[int] = set()
    candidates = [i for i, (t, r) in enumerate(texts) if t is None and r in SHARED_FROM]
    if len(candidates) > 1 and len(raw) <= MAX_LENGTH:  # 혼자만 비운 항목은 묶을 상대가 없음 → C0 그대로 (None)
        for i in candidates:
            texts[i] = (raw, texts[i][1])
            widened.add(i)

    calls, fallbacks = 0, []
    for group in _groups(texts):
        reps: dict = {}  # 형제 묶음 → 대표 위치
        for i in group:
            reps.setdefault(_sibling_key(items[i], i), i)
        family_of = {i: reps[_sibling_key(items[i], i)] for i in group}
        if len(reps) < 2:  # 부서 분리 형제만 있음 → GPT 없이 C0 문장(원문) 그대로. 넓힌 항목이면 C0처럼 비움
            for i in group:
                if i in widened:
                    texts[i] = (None, base[i].reason)
            continue
        rep_idx = list(reps.values())
        targets = [{"item_id": f"A{i + 1}", "title": items[i].title,
                    "evidence_type_codes": list(dict.fromkeys(c for j in group if family_of[j] == i for c in items[j].evidence_type_codes)),
                    **{f: getattr(items[i], f) for f in SCOPE_FIELDS}} for i in rep_idx]  # fmt: skip
        others = [{"item_id": f"A{j + 1}", "title": it.title, "evidence_type_codes": list(it.evidence_type_codes)}
                  for j, it in enumerate(items) if j not in group]  # fmt: skip
        source_sentence = texts[group[0]][0]
        problems, accepted, last = None, None, None
        for _ in range(MAX_ATTEMPTS):
            calls += 1
            output, err = _call(llm, raw, targets, others, problems)
            got, problems = ({}, [err]) if err else check(raw, source_sentence, targets, output)
            if not problems:
                accepted, last = got, output
                break
        if accepted is None:
            outcome = []
            for i in group:
                texts[i] = (None, GPT_FALLBACK_NONE) if i in widened else (texts[i][0], GPT_FALLBACK_C0)
                outcome.append(texts[i][1])
            fallbacks.append({"items": [i + 1 for i in group], "outcome": sorted(set(outcome)),
                              "causes": [p[:200] for p in (problems or [])][:10]})  # fmt: skip
            continue
        original = {g["item_id"]: (g.get("request_text") or "").strip() for g in (last or {}).get("items", [])}
        for i in group:
            t = targets[rep_idx.index(family_of[i])]
            prepended = [v for v in (t.get(f) for f in SCOPE_FIELDS) if v and not token_in(v, original[t["item_id"]]) and token_in(v, raw)]
            texts[i] = (accepted[t["item_id"]], GPT_SPLIT_SCOPE_PREPENDED if prepended else GPT_SPLIT)

    return RequestTextResult(
        texts=[RequestText(t, r) for t, r in texts],
        prompt_version=PROMPT_VERSION if calls else None,
        model=getattr(llm, "model", None) if calls else None,
        gpt_calls=calls,
        fallbacks=fallbacks,
    )
