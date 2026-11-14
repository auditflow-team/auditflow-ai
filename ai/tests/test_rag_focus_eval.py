"""Document Focus 비교 평가기 — 가짜 코퍼스·백엔드만. 네트워크·DB·모델 호출 없음.

확인: 고정 Top 5를 DocRef로 풀어 운영 서비스를 문서당 1회 호출, 지표 계산(검증 통과 vs 선택만), 비용 상한 중단,
비교 조건(입력 해시·프롬프트·코퍼스 지문) 불일치 거부, dry-run이 모델을 부르지 않고 프롬프트 크기만 셈.
"""

import json

import pytest

from rag_focus_eval import build_input
from rag_focus_eval.cli import DryRunBackend, estimate_usd
from rag_focus_eval.evaluate import compare, documents_by_key, metrics, run_eval
from rag_service.document_focus import DocumentFocusService
from test_document_focus import CHUNKS, GOOD, NONE, PAGES, FakeBackend

ITEMS = [
    {"candidate_id": "G1", "item_no": 1, "request_text": "CHG-2507 함량 시험 결과는?", "top5": ["DOC-001", "DOC-002"],
     "labels": {"DOC-001": {"strict": ["4. 세부 결과"], "corrected": ["4. 세부 결과"]}}},
    {"candidate_id": "G1", "item_no": 2, "request_text": "CHG-2507 함량 시험 결과는?", "top5": ["DOC-002", "DOC-001"],
     "labels": {"DOC-001": {"strict": [], "corrected": ["1. 목적"]}}},
]
REPLIES = {"원자재 변경 Validation Report": GOOD, "Stability 보고서": NONE}


def page_source(ref):
    return PAGES[ref]


def test_runs_the_production_service_once_per_document_with_frozen_top5():
    be = FakeBackend(REPLIES)
    out = run_eval(ITEMS, DocumentFocusService(be), CHUNKS, page_source)
    assert len(be.calls) == 4 and len(out["rows"]) == 4 and len(out["top5_wall_ms"]) == 2
    assert [(r["item_no"], r["rank"], r["doc_key"]) for r in out["rows"]] == [(1, 1, "DOC-001"), (1, 2, "DOC-002"),
                                                                              (2, 1, "DOC-002"), (2, 2, "DOC-001")]
    first = out["rows"][0]
    assert first["status"] == "ANSWERED" and first["chosen_section"] == "4. 세부 결과" and first["page"] == 2
    assert first["input_tokens"] == 1200 and first["called"] is True


def test_metrics_separate_shown_summary_from_model_choice_and_count_cost():
    out = run_eval(ITEMS, DocumentFocusService(FakeBackend(REPLIES)), CHUNKS, page_source)
    m = metrics(out["rows"], out["top5_wall_ms"], price_in_per_m=1.0, price_out_per_m=10.0)
    assert m["labelled_pairs"] == 2 and m["strict_pairs"] == 1
    assert m["section_at1_corrected"] == 0.5  # item 2의 정답은 '1. 목적' — 모델은 '4. 세부 결과'
    assert m["section_at1_strict"] == 1.0
    assert m["unlabelled_no_evidence_rate"] == 1.0 and m["validation_pass_rate"] == 1.0
    assert m["identifier_recall"] == 1.0  # 인용의 98.7, 95.0~105.0 ... 이 요약에 그대로
    assert m["tokens"]["input_total"] == 4 * 1200 and m["cost_usd"] == round(4 * 1200 / 1e6 + 4 * 80 * 10 / 1e6, 4)


def test_unverified_counts_as_a_miss_for_shown_summary_but_not_for_selection():
    bad = {**GOOD, "summary": "함량 시험 결과는 99.9%입니다."}  # 원문에 없는 숫자 → UNSUPPORTED_FACT
    out = run_eval(ITEMS[:1], DocumentFocusService(FakeBackend({**REPLIES, "원자재 변경 Validation Report": bad})), CHUNKS, page_source)
    m = metrics(out["rows"], out["top5_wall_ms"])
    assert out["rows"][0]["status"] == "UNVERIFIED" and m["reason_counts"]["UNSUPPORTED_FACT"] == 1
    # 화면에는 요약이 없지만(summary None) 실패 분석용 원출력은 평가 행에 남음
    assert out["rows"][0]["summary"] is None and out["rows"][0]["raw_summary"] == bad["summary"]
    assert m["section_at1_corrected"] == 0.0 and m["selection_at1_corrected"] == 1.0
    assert m["validation_pass_rate"] == 0.0 and m["cost_usd"] is None


def test_budget_stops_before_the_next_item():
    be = FakeBackend(REPLIES)
    out = run_eval(ITEMS, DocumentFocusService(be), CHUNKS, page_source, budget=lambda rows: not rows)
    assert out["stopped"] == "budget reached before item 2" and len(be.calls) == 2


def test_external_backend_without_approval_sends_nothing():
    be = FakeBackend(REPLIES, runs_locally=False)
    out = run_eval(ITEMS, DocumentFocusService(be), CHUNKS, page_source)
    assert be.calls == [] and {r["reason"] for r in out["rows"]} == {"EXTERNAL_DOC_TRANSFER_BLOCKED"}
    assert metrics(out["rows"], out["top5_wall_ms"])["called"] == 0


def test_unknown_document_key_fails_instead_of_silently_skipping():
    with pytest.raises(ValueError, match="not in the corpus"):
        run_eval([{**ITEMS[0], "top5": ["DOC-404"]}], DocumentFocusService(FakeBackend(REPLIES)), CHUNKS, page_source)
    assert set(documents_by_key(CHUNKS)) == {"DOC-001", "DOC-002"}


def test_dry_run_counts_prompt_size_without_a_model():
    be = DryRunBackend()
    out = run_eval(ITEMS, DocumentFocusService(be), CHUNKS, page_source)
    assert len(be.prompt_chars) == 4 and all(c > 0 for c in be.prompt_chars)
    assert {r["status"] for r in out["rows"]} == {"NO_EVIDENCE"}
    assert estimate_usd([1000, 1000], 1.0, 400, 1.0, 10.0) == round(2000 / 1e6 + 800 * 10 / 1e6, 4)


def test_compare_refuses_runs_with_different_inputs_and_reports_agreement():
    rows = run_eval(ITEMS, DocumentFocusService(FakeBackend(REPLIES)), CHUNKS, page_source)
    meta = {"label": "a", "input_sha256": "x", "prompt_version": "p", "corpus_fingerprint": "c", "schema": "s"}
    a = {"meta": meta, "metrics": metrics(rows["rows"], rows["top5_wall_ms"]), "rows": rows["rows"]}
    b = {**a, "meta": {**meta, "label": "b"}}
    out = compare(a, b)
    assert out["labelled_pairs_compared"] == 2 and out["same_section_choice"] == 2
    with pytest.raises(ValueError, match="corpus_fingerprint"):
        compare(a, {**b, "meta": {**meta, "corpus_fingerprint": "other"}})


def test_build_input_keeps_section_names_only_and_maps_header_to_null():
    source = {"session": "s", "items": [{"candidate_id": "G1", "item_no": 1, "request_text": "질문", "gold": "본문 인용 …"}]}
    sections = {"rows": [{"candidate_id": "G1", "item_no": 1, "split": "dev38", "top5": ["DOC-001", "DOC-009"],
                          "gold": [{"doc": "DOC-001", "sections_strict": ["(none)"], "sections_corrected": ["(none)", "2. 요청"]},
                                   {"doc": "DOC-404", "sections_strict": ["1. 밖"], "sections_corrected": ["1. 밖"]},
                                   {"doc": "DOC-009", "sections_strict": [], "sections_corrected": []}]}]}
    out = build_input.build(source, sections)
    assert out["items"][0]["labels"] == {"DOC-001": {"strict": [None], "corrected": [None, "2. 요청"]}}
    assert "본문 인용" not in json.dumps(out, ensure_ascii=False)  # Gold 인용 원문은 옮기지 않음
