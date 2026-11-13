"""Residual safety checks use synthetic inputs, never dataset IDs or labels."""
from types import SimpleNamespace
import pytest
from app.action_items.extraction import LlmActionItem, LlmExtraction, ExtractionError, extract_action_items
from app.action_items.request_text import build_request_texts


def item(title, description, code="CHANGE_CONTROL", **scope):
    return LlmActionItem(title=title,description=description,evidence_type_codes=[code],
        **{f:scope.get(f) for f in ("product_code","lot_code","change_number")})


class QueueLLM:
    model="fixture"
    def __init__(self,*responses):self.responses=list(responses);self.calls=[]
    def parse(self,system,user,schema):
        self.calls.append((system,user,schema))
        return self.responses.pop(0)


def test_independent_document_requests_and_direct_question_retry_without_manufacturing_items():
    parts=["CHG-8888 변경 승인 기록 보여줘.","그리고 이 변경의 영향 평가 문서 찾아줘.","이 변경은 단계별로 언제 적용됐나요?"]
    raw=" ".join(parts)
    merged=LlmExtraction(items=[item("승인",raw,change_number="CHG-8888")])
    separate=LlmExtraction(items=[item(str(i),s,change_number="CHG-8888") for i,s in enumerate(parts)])
    llm=QueueLLM(merged,separate)
    result=extract_action_items(raw,llm)
    assert len(llm.calls)==2 and all(c[1]==raw and c[2] is LlmExtraction for c in llm.calls)
    assert [i.description for i in result.items]==parts
    assert len(result.items)==3 and any("재추출" in c for c in result.corrections)


def test_unverified_sentence_coverage_fails_closed_after_exactly_one_retry():
    raw="CHG-8888 승인 기록 보여줘. 영향 평가 문서 찾아줘. 언제 적용됐나요?"
    merged=LlmExtraction(items=[item("승인",raw)])
    llm=QueueLLM(merged,merged)
    with pytest.raises(ExtractionError,match="수동 확인"):
        extract_action_items(raw,llm)
    assert len(llm.calls)==2


def test_repeated_record_and_declarative_condition_remain_one_call_one_item():
    raw="CHG-8888 승인 기록 보여줘. 누가 언제 승인했는지 확인할 수 있어야 합니다. 그 기록 사본을 제출해 주세요."
    llm=QueueLLM(LlmExtraction(items=[item("승인",raw,change_number="CHG-8888")]))
    assert len(extract_action_items(raw,llm).items)==1 and len(llm.calls)==1


def test_broad_raw_descriptions_do_not_bypass_coverage_using_item_count():
    parts=["승인 기록 보여줘.","영향 평가 문서 찾아줘.","언제 적용됐나요?"];raw=" ".join(parts)
    broad=LlmExtraction(items=[item(str(i),raw) for i in range(3)])
    llm=QueueLLM(broad,LlmExtraction(items=[item(str(i),s) for i,s in enumerate(parts)]))
    assert len(extract_action_items(raw,llm).items)==3 and len(llm.calls)==2


def test_explicit_reference_inherits_only_one_grounded_preceding_identifier():
    first="CHG-8888 승인 기록 보여줘.";second="이 변경의 영향 평가 문서 찾아줘."
    llm=QueueLLM(LlmExtraction(items=[item("승인",first,change_number="CHG-8888"),item("영향",second)]))
    result=extract_action_items(first+" "+second,llm)
    assert result.items[1].change_number=="CHG-8888"
    assert result.items[1].product_code is None and result.items[1].lot_code is None


@pytest.mark.parametrize("prefix",["CHG-8888 및 CHG-9999 승인 기록 보여줘.","CHG-8888 승인 기록 보여줘.\n\n"])
def test_explicit_reference_does_not_guess_multiple_or_previous_paragraph_candidates(prefix):
    text=prefix+" 이 변경의 영향 문서 찾아줘."
    out=extract_action_items(text,QueueLLM(LlmExtraction(items=[item("영향","이 변경의 영향 문서 찾아줘.")])))
    assert out.items[0].change_number is None


def test_implicit_supplier_context_keeps_scope_empty_and_blocks_search_instead_of_broadening():
    a="CHG-8888 원료 변경 기록 가져와.";b="새 공급업체 평가 기록 가져와."
    out=extract_action_items(a+" "+b,QueueLLM(LlmExtraction(items=[item("변경",a,change_number="CHG-8888"),item("평가",b)])))
    texts=build_request_texts(a+" "+b,out.items)
    assert out.items[1].change_number is None
    assert texts[0].text==a and texts[1].text is None and texts[1].reason=="SCOPE_CONTEXT_AMBIGUOUS"


def test_different_evidence_type_does_not_receive_other_tasks_scope_or_context_block():
    a="L-3333 CoA 가져와.";b="새 공급업체 평가 기록 가져와."
    out=extract_action_items(a+" "+b,QueueLLM(LlmExtraction(items=[item("CoA",a,"COA",lot_code="L-3333"),item("평가",b)])))
    assert out.items[1].lot_code is None
    assert build_request_texts(a+" "+b,out.items)[1].text==b


def test_explicit_unrestricted_request_stays_unrestricted():
    a="CHG-8888 변경 기록 가져와.";b="모든 변경의 평가 기록 가져와."
    out=extract_action_items(a+" "+b,QueueLLM(LlmExtraction(items=[item("변경",a,change_number="CHG-8888"),item("평가",b)])))
    assert out.items[1].change_number is None and build_request_texts(a+" "+b,out.items)[1].text==b


def trial_items(second="장기 안정성 시험 결과도 가져와.",third="가속 안정성 시험 결과도 가져와."):
    first="L-3333 Stability 원자료 가져와."
    def make(title,desc):return SimpleNamespace(title=title,description=desc,evidence_type_codes=["STABILITY"],product_code=None,lot_code="L-3333",change_number=None)
    return [make("원자료",first),make("장기",second),make("가속",third)]


def test_literal_shared_request_suffix_restores_each_nonoverlapping_object_without_merging():
    raw="L-3333 Stability 원자료 가져와. 장기 안정성 시험 결과와 가속 안정성 시험 결과도 가져와."
    original=trial_items();out=build_request_texts(raw,original)
    assert len(out)==3 and [r.text for r in out]==["L-3333 Stability 원자료 가져와.","L-3333 장기 안정성 시험 결과 가져와.","L-3333 가속 안정성 시험 결과 가져와."]
    assert out[1].reason==out[2].reason=="CLAUSE_SPAN"
    for r in out[1:]:assert " ".join(raw[a:b] for a,b in r.spans) in r.text


@pytest.mark.parametrize("second",["고온 안정성 시험 결과도 가져와.","장기 안정성 시험 결과도 보여주세요."])
def test_suffix_repair_rejects_invented_object_or_request_ending(second):
    raw="L-3333 Stability 원자료 가져와. 장기 안정성 시험 결과와 가속 안정성 시험 결과도 가져와."
    out=build_request_texts(raw,trial_items(second=second))
    assert out[1].text is None and out[2].text is None



def test_unique_leading_scope_collective_request_binds_coordinated_objects():
    raw="[요청] CHG-8888 변경 승인 기록과 Validation Report를 함께 보여주세요."
    llm=QueueLLM(LlmExtraction(items=[item("승인","CHG-8888 변경 승인 기록",change_number="CHG-8888"),item("보고서","Validation Report","VALIDATION")]))
    out=extract_action_items(raw,llm)
    assert [i.change_number for i in out.items]==["CHG-8888","CHG-8888"]
    assert [i.evidence_type_codes for i in out.items]==[["CHANGE_CONTROL"],["VALIDATION"]]


@pytest.mark.parametrize("raw",[
    "CHG-8888 변경 승인 기록과 CHG-9999 Validation Report를 함께 보여주세요.",
    "CHG-8888 변경 승인 기록과 무관한 Validation Report를 함께 보여주세요.",
    "CHG-8888 변경 승인 기록 보여주세요. Validation Report도 함께 보여주세요.",
    "CHG-8888 변경 승인 기록과 Validation Report를 보여주세요.",
])
def test_collective_scope_does_not_cross_identifiers_sentences_or_ambiguous_coordination(raw):
    a="CHG-8888 변경 승인 기록";b="Validation Report"
    out=extract_action_items(raw,QueueLLM(LlmExtraction(items=[item("승인",a,change_number="CHG-8888"),item("보고서",b,"VALIDATION")])))
    assert out.items[1].change_number is None
