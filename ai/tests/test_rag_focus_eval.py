"""Document Focus 비교 평가기 (v2) — 가짜 코퍼스·백엔드만. 네트워크·DB·모델 호출 없음.

확인: 고정 Top 5를 DocRef로 풀어 운영 서비스를 문서당 1회 호출, 근거 일치(Evidence Localization)·근거 소제목·화면 기준 지표,
비용 상한 중단, 비교 조건 불일치 거부, dry-run이 모델을 부르지 않음, 사람 검토표(라벨 없는 지표는 만들지 않음).
"""

import json

import pytest

from rag_focus_eval import build_input
from rag_focus_eval.cli import DryRunBackend, estimate_usd
from rag_focus_eval.evaluate import (compare, documents_by_key, evidence_hit, metrics, review_metrics, review_rows, run_eval)
from rag_service.document_focus import DocumentFocusService
from test_document_focus import CHUNKS, GOOD, NONE, PAGES, FakeBackend

ITEMS = [
    {"candidate_id": "G1", "item_no": 1, "request_text": "CHG-2507 함량 시험 결과는?", "top5": ["DOC-001", "DOC-002"],
     "labels": {"DOC-001": {"strict": ["4. 세부 결과"], "corrected": ["4. 세부 결과"]}}},
    {"candidate_id": "G1", "item_no": 2, "request_text": "CHG-2507 함량 시험 결과는?", "top5": ["DOC-002", "DOC-001"],
     "labels": {"DOC-001": {"strict": [], "corrected": ["1. 목적"]}}},
]
GOLD_QUOTES = {"G1#1#DOC-001": ["함량 시험 결과 98.7%로 기준 95.0~105.0%를 충족하였다."],
               "G1#2#DOC-001": ["이 보고서는 CHG-2507 변경의 Validation 결과를 정리한다."]}
REPLIES = {"원자재 변경 Validation Report": GOOD, "Stability 보고서": NONE}


def page_source(ref):
    return PAGES[ref]


def run(items=ITEMS, replies=REPLIES, **kw):
    return run_eval(items, DocumentFocusService(FakeBackend(replies)), CHUNKS, page_source, gold_quotes=GOLD_QUOTES, **kw)


def test_runs_the_production_service_once_per_document_with_frozen_top5():
    be = FakeBackend(REPLIES)
    out = run_eval(ITEMS, DocumentFocusService(be), CHUNKS, page_source, gold_quotes=GOLD_QUOTES)
    assert len(be.calls) == 4 and len(out["rows"]) == 4 and len(out["top5_wall_ms"]) == 2
    first = out["rows"][0]
    assert (first["status"], first["evidence_section"], first["page"], first["evidence_lines"]) == ("ANSWERED", "4. 세부 결과", 2, [5])
    assert first["evidence_hit"] is True and first["input_tokens"] == 1200 and first["called"] is True


def test_metrics_separate_evidence_section_and_screen_results():
    out = run()
    m = metrics(out["rows"], out["top5_wall_ms"], price_in_per_m=1.0, price_out_per_m=10.0)
    assert (m["labelled_pairs"], m["strict_pairs"], m["gold_quote_pairs"]) == (2, 1, 2)
    assert m["evidence_localization"] == 0.5  # item 2의 정답 근거는 '1. 목적' 줄 — 모델은 함량 줄을 고름
    assert m["evidence_section_at1_corrected"] == 0.5 and m["section_at1_corrected"] == 0.5 and m["section_at1_strict"] == 1.0
    assert m["screen_correct_auto"] == 0.5
    assert m["unlabelled_no_evidence_rate"] == 1.0 and m["validation_pass_rate"] == 1.0
    assert set(m["needs_human_labels"]) == {"groundedness", "relevance", "completeness", "identifier_accuracy",
                                            "source_consistency", "validator_verdict"}  # 라벨 없는 지표는 계산하지 않음
    assert not any(k.startswith(("summary_", "shown_")) for k in m)  # 자동 지표에 요약 정확도가 섞이지 않음
    assert m["cost_usd"] == round(4 * 1200 / 1e6 + 4 * 80 * 10 / 1e6, 4)


def test_unverified_keeps_the_evidence_section_but_not_the_screen_result():
    bad = {**GOOD, "summary": "함량 시험 결과는 99.9%입니다."}  # 근거에 없는 숫자 → UNSUPPORTED_FACT
    out = run(ITEMS[:1], {**REPLIES, "원자재 변경 Validation Report": bad})
    m = metrics(out["rows"], out["top5_wall_ms"])
    r = out["rows"][0]
    assert (r["status"], r["reason"], r["summary"], r["raw_summary"]) == ("UNVERIFIED", "UNSUPPORTED_FACT", None, bad["summary"])
    assert m["evidence_section_at1_corrected"] == 1.0 and m["section_at1_corrected"] == 0.0 and m["cost_usd"] is None


def test_evidence_hit_needs_20_contiguous_characters_or_the_whole_short_gold_quote():
    gold = ["효과성은 후속 3개 RM-17 입고 Lot에 대한 라벨 대조 기록 완전성을 기준으로 확인한다. 이 패키지는 합성 문서다."]
    assert evidence_hit("효과성은 후속 3개 RM-17 입고 Lot에 대한 라벨 대조 기록\n완전성을 기준으로 확인한다.", gold) is True
    assert evidence_hit("효과성 확인은 조치가 수행됐다는 사실과 재발 방지 효과를 분리한다.", gold) is False  # 제목만 비슷
    assert evidence_hit("승인일 2025-07-18", ["2025-07-18"]) is True
    assert evidence_hit(None, gold) is False and evidence_hit("x", []) is None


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
        run([{**ITEMS[0], "top5": ["DOC-404"]}])
    assert set(documents_by_key(CHUNKS)) == {"DOC-001", "DOC-002"}


def test_dry_run_counts_prompt_size_without_a_model():
    be = DryRunBackend()
    out = run_eval(ITEMS, DocumentFocusService(be), CHUNKS, page_source)
    assert len(be.prompt_chars) == 4 and all(c > 0 for c in be.prompt_chars)
    assert {r["status"] for r in out["rows"]} == {"NO_EVIDENCE"}
    assert estimate_usd([1000, 1000], 1.0, 400, 1.0, 10.0) == round(2000 / 1e6 + 800 * 10 / 1e6, 4)


def test_compare_refuses_runs_with_different_inputs_and_reports_agreement():
    out = run()
    meta = {"label": "a", "input_sha256": "x", "prompt_version": "p", "corpus_fingerprint": "c", "schema": "s"}
    a = {"meta": meta, "metrics": metrics(out["rows"], out["top5_wall_ms"]), "rows": out["rows"]}
    b = {**a, "meta": {**meta, "label": "b"}}
    res = compare(a, b)
    assert res["labelled_pairs_compared"] == 2 and res["same_evidence_section"] == 2
    with pytest.raises(ValueError, match="prompt_version"):
        compare(a, {**b, "meta": {**meta, "prompt_version": "document-focus-v1"}})


def test_review_sheet_has_every_document_and_human_cells_start_unreviewed():
    out = run()
    sheet = review_rows(out["rows"])
    assert len(sheet) == len(out["rows"]) == 4  # 모든 문서 (NO_EVIDENCE 포함)
    first = sheet[0]
    assert (first["action_item"], first["auto_status"], first["auto_returned_section"], first["auto_summary_shown"]) == \
        ("G1#1", "ANSWERED", "4. 세부 결과", "Y")
    assert first["auto_evidence_lines"] == "5" and first["auto_evidence_text"].startswith("함량 시험 결과 98.7%")
    assert all(r[k] == "UNREVIEWED" for r in sheet for k in
               ("groundedness", "relevance", "completeness", "identifier_accuracy", "source_consistency", "validator_verdict"))
    # 사람이 아무것도 채우지 않으면 요약 정확도는 계산되지 않음 (추정 금지)
    m = review_metrics(sheet)
    assert m["shown_summaries"] == 2 and m["shown_groundedness"] == {"pass": 0, "reviewed": 0, "rate": None, "unreviewed": 2}


def test_review_metrics_count_only_cells_a_person_filled():
    bad = {**GOOD, "summary": "함량 시험 결과는 99.9%입니다."}
    sheet = review_rows(run(ITEMS[:1], {**REPLIES, "원자재 변경 Validation Report": bad})["rows"])
    blocked = sheet[0]
    assert (blocked["auto_status"], blocked["auto_summary_shown"], blocked["auto_summary"]) == ("UNVERIFIED", "N", bad["summary"])
    shown = {**blocked, "auto_status": "ANSWERED", "auto_summary_shown": "Y"}
    filled = [{**blocked, "validator_verdict": "PASS"},
              {**shown, "groundedness": "PASS", "relevance": "FAIL", "completeness": "PASS", "identifier_accuracy": "PASS",
               "source_consistency": "PASS"},
              {**shown, "groundedness": "NA"}]  # NA·UNREVIEWED는 분모에서 빠짐
    m = review_metrics(filled)
    assert m["shown_groundedness"] == {"pass": 1, "reviewed": 1, "rate": 1.0, "unreviewed": 0}
    assert m["shown_relevance"]["rate"] == 0.0 and m["shown_completeness"]["unreviewed"] == 1
    assert m["shown_all_criteria_pass"] == {"pass": 0, "reviewed": 1}  # Relevance FAIL
    assert (m["validator_correct_block"], m["validator_false_block"], m["blocks_reviewed"]) == (1, 0, 1)


def test_build_input_keeps_section_names_only_and_maps_header_to_null():
    source = {"session": "s", "items": [{"candidate_id": "G1", "item_no": 1, "request_text": "질문",
                                        "gold": [{"doc_id": "DOC-001", "page": 1, "quote": "본문 인용 …"},
                                                 {"doc_id": "DOC-009", "page": 1, "quote": "라벨 없는 문서 인용"}]}]}
    sections = {"rows": [{"candidate_id": "G1", "item_no": 1, "split": "dev38", "top5": ["DOC-001", "DOC-009"],
                          "gold": [{"doc": "DOC-001", "sections_strict": ["(none)"], "sections_corrected": ["(none)", "2. 요청"]},
                                   {"doc": "DOC-404", "sections_strict": ["1. 밖"], "sections_corrected": ["1. 밖"]},
                                   {"doc": "DOC-009", "sections_strict": [], "sections_corrected": []}]}]}
    out = build_input.build(source, sections)
    assert out["items"][0]["labels"] == {"DOC-001": {"strict": [None], "corrected": [None, "2. 요청"]}}
    assert "본문 인용" not in json.dumps(out, ensure_ascii=False)  # 입력 파일에는 Gold 인용 원문을 넣지 않음
    gq = build_input.build_gold_quotes(source, out)
    assert gq["quotes"] == {"G1#1#DOC-001": ["본문 인용 …"]}  # 라벨 쌍의 기존 Gold 인용만, 새로 만들지 않음


def test_only_selects_named_items_in_input_order_and_rejects_unknown_ones():
    from rag_focus_eval.cli import select_items
    assert [i["item_no"] for i in select_items(ITEMS, "G1#2, G1#1")] == [1, 2]
    assert select_items(ITEMS, None) is ITEMS
    with pytest.raises(SystemExit, match="unknown items"):
        select_items(ITEMS, "G9#1")


def test_short_table_row_evidence_inside_the_gold_quote_counts_but_tiny_fragments_do_not():
    gold = ["시험항목 규격 결과 판정 함량 98.0–102.0% 99.6% Pass 수분 NMT 0.50% 0.18% Pass 표의 값은 합성 레코드다."]
    assert evidence_hit("수분 NMT 0.50% 0.18% Pass", gold) is True  # 19자 — 통째로 Gold 안
    assert evidence_hit("Pass", gold) is False  # 너무 짧은 조각은 일치로 보지 않음
    assert evidence_hit("수분 NMT 0.60% 0.18% Pass", gold) is False  # 값이 다르면 불일치


def test_review_sheet_puts_blocked_gold_pairs_first_then_gold_then_the_rest():
    low = {**GOOD, "summary": "보관 조건과 장비 교정 이력 정리입니다."}  # 근거 줄과 동떨어짐 → LOW_OVERLAP
    rows = run(replies={**REPLIES, "원자재 변경 Validation Report": low})["rows"]
    sheet = review_rows(rows)
    assert [(r["review_priority"], r["action_item"], r["doc_key"]) for r in sheet] == [
        ("P1", "G1#1", "DOC-001"),  # Gold 소제목·근거인데 LOW_OVERLAP
        ("P2", "G1#2", "DOC-001"),  # 나머지 Gold 쌍 (근거 소제목이 Gold와 다름)
        ("P5", "G1#1", "DOC-002"), ("P5", "G1#2", "DOC-002")]  # 근거 없음
    assert sheet[0]["priority_reason"].startswith("REVIEW_REQUIRED") and sheet[0]["auto_evidence_section"] == "4. 세부 결과"
    assert sheet[0]["groundedness"] == "UNREVIEWED"  # 우선순위는 판정이 아님


def test_metrics_flag_documents_near_the_local_qwen_context_limit():
    out = run()
    rows = [{**r, "input_tokens": 7700} if i == 0 else r for i, r in enumerate(out["rows"])]
    t = metrics(rows, out["top5_wall_ms"])["tokens"]
    assert (t["max_input"], t["near_local_context_limit"]) == (7700, 1)
