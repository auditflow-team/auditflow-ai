"""request_text v3 (ADR-017, PROPOSED) — C0 + 공유 원문만 GPT 분리, 검증 v1.1·재생성 1회·C0 fallback. 실제 LLM 호출 없음.

가짜 LLM은 받은 target_items를 보고 정해 둔 검색어를 돌려줍니다. 추출 결과(개수·유형·범위·부서)는 이 모듈의 입력일 뿐 바뀌지 않습니다.
"""

import hashlib
import json
from dataclasses import dataclass

from app.action_items.extraction import ExtractionError
from app.action_items.request_text_v3 import (
    GPT_FALLBACK_C0,
    GPT_FALLBACK_NONE,
    GPT_SPLIT,
    GPT_SPLIT_SCOPE_PREPENDED,
    METHOD_VERSION,
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    SplitOutput,
    build_request_texts_v3,
    check,
    novel_terms,
)

# 진단 B2+ 프롬프트(b2plus-request-text/v1)와 같은 문구 — 110문항 진단에서 평가한 그대로
PROMPT_SHA256 = "845645309e7c590868516be82a78f672b59f2faf15faa910caeb24e88a25a579"


@dataclass(frozen=True)
class Item:  # ExtractedActionItem과 같은 칸
    title: str
    description: str
    evidence_type_codes: list
    product_code: str | None = None
    lot_code: str | None = None
    change_number: str | None = None
    source_item: int | None = None


class SplitLLM:
    """target_items의 item_id → 검색어. ``answers``가 함수면 (호출 번호, target_items)로 출력을 만듦."""

    model = "fake-llm"

    def __init__(self, answers=None, error: Exception | None = None):
        self.answers, self.error, self.calls = answers, error, []

    def parse(self, system, user, schema):
        msg = json.loads(user)
        self.calls.append({"system": system, "msg": msg, "schema": schema})
        if self.error:
            raise self.error
        assert schema is SplitOutput
        targets = msg["target_items"]
        if callable(self.answers):
            items = self.answers(len(self.calls), targets)
        else:
            items = [{"item_id": t["item_id"], "request_text": self.answers[t["item_id"]]} for t in targets]
        return SplitOutput.model_validate({"items": items})


def _texts(res):
    return [(t.text, t.reason) for t in res.texts]


def test_prompt_is_the_evaluated_b2plus_prompt():
    assert hashlib.sha256(SYSTEM_PROMPT.encode("utf-8")).hexdigest() == PROMPT_SHA256
    assert PROMPT_VERSION == "request-text-split/v1" and METHOD_VERSION.startswith("request-text/v3")
    assert "DOC-" not in SYSTEM_PROMPT  # 정답 문서 ID 없음


# --- GPT를 부르지 않는 경우 (C0 그대로) ------------------------------------------------


def test_single_item_uses_the_original_without_gpt():
    raw = "CHG-2507 변경 승인 기록 보여줘."
    llm = SplitLLM(error=AssertionError("호출되면 안 됨"))
    res = build_request_texts_v3(raw, [Item("승인", raw, ["CHANGE_CONTROL"], change_number="CHG-2507")], llm)
    assert _texts(res) == [(raw, "ORIGINAL_SINGLE")] and res.gpt_calls == 0 and res.model is None and llm.calls == []


def test_items_with_their_own_sentences_keep_c0():
    raw = "CHG-2507 변경 승인 기록 보여줘. 관련 Deviation도 있었나요?"
    items = [Item("승인", "CHG-2507 변경 승인 기록 보여줘.", ["CHANGE_CONTROL"], change_number="CHG-2507", source_item=1),
             Item("Dev", "관련 Deviation도 있었나요?", ["DEVIATION"], change_number="CHG-2507", source_item=2)]
    res = build_request_texts_v3(raw, items, SplitLLM(error=AssertionError("호출되면 안 됨")))
    assert _texts(res) == [("CHG-2507 변경 승인 기록 보여줘.", "ORIGINAL_SPAN"), ("CHG-2507 관련 Deviation도 있었나요?", "ORIGINAL_SPAN")]


def test_department_split_siblings_use_the_original_without_gpt():
    """부서 분리 형제(같은 source_item)는 검색 대상이 같음 → GPT 분리 대상에서 빼고 원문 그대로 (ADR-017)."""
    raw = "CHG-2507 변경 승인 기록과 Validation Report를 함께 보여주세요."
    items = [Item("a — 변경관리", raw, ["CHANGE_CONTROL"], change_number="CHG-2507", source_item=1),
             Item("a — Validation", raw, ["VALIDATION"], change_number="CHG-2507", source_item=1)]
    llm = SplitLLM(error=AssertionError("호출되면 안 됨"))
    res = build_request_texts_v3(raw, items, llm)
    assert _texts(res) == [(raw, "ORIGINAL_SINGLE"), (raw, "ORIGINAL_SINGLE")] and res.gpt_calls == 0


# --- GPT 분리 ----------------------------------------------------------------------


RAW2 = "CHG-2507 Validation Report와 Stability 자료를 보여주세요."
ITEMS2 = [Item("VR", "Validation Report", ["VALIDATION"], change_number="CHG-2507", source_item=1),
          Item("STB", "Stability 자료", ["STABILITY"], change_number="CHG-2507", source_item=2)]


def test_two_requirements_in_one_sentence_get_their_own_text():
    llm = SplitLLM({"A1": "CHG-2507 Validation Report를 보여주세요.", "A2": "CHG-2507 Stability 자료를 보여주세요."})
    res = build_request_texts_v3(RAW2, ITEMS2, llm)
    assert _texts(res) == [("CHG-2507 Validation Report를 보여주세요.", GPT_SPLIT), ("CHG-2507 Stability 자료를 보여주세요.", GPT_SPLIT)]
    assert (res.gpt_calls, res.model, res.prompt_version, res.fallbacks) == (1, "fake-llm", PROMPT_VERSION, [])
    sent = llm.calls[0]["msg"]
    assert sent["request_text_source"] == RAW2 and [t["item_id"] for t in sent["target_items"]] == ["A1", "A2"]
    assert all("description" not in t for t in sent["target_items"])  # 보내는 것: 원문 + 제목·유형·범위만


def test_missing_scope_value_is_prepended_from_the_item():
    llm = SplitLLM({"A1": "Validation Report를 보여주세요.", "A2": "Stability 자료를 보여주세요."})
    res = build_request_texts_v3(RAW2, ITEMS2, llm)
    assert _texts(res) == [("CHG-2507 Validation Report를 보여주세요.", GPT_SPLIT_SCOPE_PREPENDED),
                           ("CHG-2507 Stability 자료를 보여주세요.", GPT_SPLIT_SCOPE_PREPENDED)]


def test_invalid_output_is_regenerated_once():
    def answers(n, targets):
        if n == 1:  # 원문에 없는 단어
            return [{"item_id": t["item_id"], "request_text": "CHG-2507 밸리데이션 최종 보고서"} for t in targets]
        return [{"item_id": "A1", "request_text": "CHG-2507 Validation Report"}, {"item_id": "A2", "request_text": "CHG-2507 Stability 자료"}]

    llm = SplitLLM(answers)
    res = build_request_texts_v3(RAW2, ITEMS2, llm)
    assert res.gpt_calls == 2 and [r for _, r in _texts(res)] == [GPT_SPLIT, GPT_SPLIT]
    assert "previous_output_problems" in llm.calls[1]["msg"]


def test_two_failures_fall_back_to_none_for_sentences_c0_left_empty():
    """C0가 비웠던 항목(같은 문장 공유)은 검증 실패 시 다시 None → 자동 검색 차단, 직원이 직접 입력 (fail-closed)."""
    llm = SplitLLM(lambda n, targets: [{"item_id": "A1", "request_text": "CHG-2601 Validation Report"}])  # id 누락 + 없는 식별자
    res = build_request_texts_v3(RAW2, ITEMS2, llm)
    assert _texts(res) == [(None, GPT_FALLBACK_NONE), (None, GPT_FALLBACK_NONE)] and res.gpt_calls == 2
    assert res.fallbacks[0]["items"] == [1, 2] and res.fallbacks[0]["outcome"] == [GPT_FALLBACK_NONE]


def test_llm_error_falls_back_without_raising():
    res = build_request_texts_v3(RAW2, ITEMS2, SplitLLM(error=ExtractionError("LLM을 사용할 수 없습니다")))
    assert _texts(res) == [(None, GPT_FALLBACK_NONE), (None, GPT_FALLBACK_NONE)]
    assert res.fallbacks[0]["causes"] == ["API/파싱 오류 ExtractionError"]  # 오류 메시지 본문은 남기지 않음


def test_wrong_schema_response_falls_back_without_raising():
    """LLM이 다른 스키마(예: 추출 결과)를 돌려줘도 예외 없이 fallback — 요청 등록 API가 500이 되면 안 됨."""
    from app.action_items.extraction import LlmActionItem, LlmExtraction

    class WrongLLM:
        model = "fake-llm"

        def parse(self, system, user, schema):
            return LlmExtraction(items=[LlmActionItem(title="t", description="d", evidence_type_codes=["SOP"], product_code=None,
                                                      lot_code=None, change_number=None)])

    res = build_request_texts_v3(RAW2, ITEMS2, WrongLLM())
    assert _texts(res) == [(None, GPT_FALLBACK_NONE), (None, GPT_FALLBACK_NONE)] and res.gpt_calls == 2


def test_duplicate_or_missing_item_ids_are_rejected():
    targets = [{"item_id": "A1"}, {"item_id": "A2"}]
    for got in ([{"item_id": "A1", "request_text": "x y"}, {"item_id": "A1", "request_text": "x y"}],
                [{"item_id": None, "request_text": "x y"}, {"item_id": None, "request_text": "x y"}],
                [{"item_id": "A1", "request_text": "x y"}]):
        assert check("x y", "x y", targets, {"items": got})[1][0].startswith("item_id 불일치")


def test_shared_c0_text_falls_back_to_that_text():
    """C0가 같은 문장을 준 항목(서로 다른 source)은 실패하면 그 문장(C0) 그대로."""
    raw = "DEV-2507-03 조사 기록과 CAPA 효과성 확인 근거를 주세요."
    items = [Item("조사 기록", raw, ["DEVIATION"], source_item=1), Item("CAPA 효과성", raw, ["CAPA"], source_item=2)]
    res = build_request_texts_v3(raw, items, SplitLLM(lambda n, t: [{"item_id": x["item_id"], "request_text": "CAPA"} for x in t]))
    assert _texts(res) == [(raw, GPT_FALLBACK_C0), (raw, GPT_FALLBACK_C0)]


def test_follow_up_item_must_keep_the_shared_incident_number():
    """공통 원문의 문서·일탈 번호가 검색어에 하나도 없으면 재생성 (예: 후속 CAPA 검색어에 DEV 번호 유지)."""
    raw = "DEV-2507-03 조사 기록과 CAPA 효과성 확인 근거를 주세요."
    items = [Item("조사 기록", raw, ["DEVIATION"], source_item=1), Item("CAPA 효과성", raw, ["CAPA"], source_item=2)]

    def answers(n, targets):
        capa = "CAPA 효과성 확인 근거를 주세요." if n == 1 else "DEV-2507-03 CAPA 효과성 확인 근거를 주세요."
        return [{"item_id": "A1", "request_text": "DEV-2507-03 조사 기록을 주세요."}, {"item_id": "A2", "request_text": capa}]

    res = build_request_texts_v3(raw, items, SplitLLM(answers))
    assert res.gpt_calls == 2
    assert _texts(res) == [("DEV-2507-03 조사 기록을 주세요.", GPT_SPLIT), ("DEV-2507-03 CAPA 효과성 확인 근거를 주세요.", GPT_SPLIT)]


def test_mixed_group_sends_one_representative_per_sibling_family():
    """형제(부서 분리)와 다른 업무가 같은 문장을 공유하면 형제 대표 1건만 보내고 형제는 같은 검색어를 받음."""
    raw = "CHG-2507 변경 승인 기록과 Validation Report, 그리고 교육 기록을 보여주세요."
    items = [Item("승인·VR — 변경관리", "승인·VR", ["CHANGE_CONTROL"], change_number="CHG-2507", source_item=1),
             Item("승인·VR — Validation", "승인·VR", ["VALIDATION"], change_number="CHG-2507", source_item=1),
             Item("교육 기록", "교육 기록", ["TRAINING"], change_number="CHG-2507", source_item=2)]
    llm = SplitLLM({"A1": "CHG-2507 변경 승인 기록과 Validation Report를 보여주세요.", "A3": "CHG-2507 교육 기록을 보여주세요."})
    res = build_request_texts_v3(raw, items, llm)
    targets = llm.calls[0]["msg"]["target_items"]
    assert [t["item_id"] for t in targets] == ["A1", "A3"]
    assert targets[0]["evidence_type_codes"] == ["CHANGE_CONTROL", "VALIDATION"]  # 형제 유형을 합쳐 보냄
    assert [t for t, _ in _texts(res)] == ["CHG-2507 변경 승인 기록과 Validation Report를 보여주세요."] * 2 + ["CHG-2507 교육 기록을 보여주세요."]


def test_items_and_order_are_not_changed():
    llm = SplitLLM({"A1": "CHG-2507 Validation Report를 보여주세요.", "A2": "CHG-2507 Stability 자료를 보여주세요."})
    items = list(ITEMS2)
    res = build_request_texts_v3(RAW2, items, llm)
    assert items == ITEMS2 and len(res.texts) == len(items)


# --- 검증 규칙 v1.1 ------------------------------------------------------------------


def test_check_rule_v11_excludes_material_and_supplier_codes():
    raw = "RM-17 새 공급업체 SUP-02 평가 기록과 CoA를 가져와"
    targets = [{"item_id": "A1", "product_code": None, "lot_code": None, "change_number": None},
               {"item_id": "A2", "product_code": None, "lot_code": None, "change_number": None}]
    out = {"items": [{"item_id": "A1", "request_text": "새 공급업체 평가 기록을 가져와"}, {"item_id": "A2", "request_text": "CoA를 가져와"}]}
    _, problems = check(raw, raw, targets, out)
    assert problems == []  # RM-·SUP-는 공통 번호 검사에서 제외 (v1.1)


def test_novel_terms_allow_detached_particles_only():
    assert novel_terms("CAPA를 주세요", "CAPA 효과성 확인 근거를 주세요.") == []
    assert novel_terms("CAPA 최종 승인본", "CAPA 효과성 확인 근거를 주세요.") == ["최종", "승인본"]
