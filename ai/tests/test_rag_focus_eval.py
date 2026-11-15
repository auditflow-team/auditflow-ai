"""Document Focus 비교 평가기 (v3) — 가짜 코퍼스·백엔드만. 네트워크·DB·모델 호출 없음.

확인: 고정 Top 5를 DocRef로 풀어 운영 서비스를 문서당 1회 호출, 근거 커버리지·출처 소제목/페이지·요청 항목 충족 지표,
비용 상한 중단, 비교 조건 불일치 거부, dry-run이 모델을 부르지 않음, 사람 검토표(라벨 없는 지표는 만들지 않음).
"""

import json

import pytest

from rag_focus_eval import build_input
from rag_focus_eval.cli import DryRunBackend, estimate_usd, select_items
from rag_focus_eval.evaluate import (compare, documents_by_key, evidence_hit, metrics, review_metrics, review_rows, run_eval)
from rag_service.document_focus import DocumentFocusService
from test_document_focus import CHUNKS, GOOD, NONE, PAGES, FakeBackend, answer

ITEMS = [
    {"candidate_id": "G1", "item_no": 1, "request_text": "CHG-2507 함량 시험 결과는?", "top5": ["DOC-001", "DOC-002"],
     "labels": {"DOC-001": {"strict": ["4. 세부 결과"], "corrected": ["4. 세부 결과"]}}},
    {"candidate_id": "G1", "item_no": 2, "request_text": "이 보고서의 목적과 함량 시험 결과는?", "top5": ["DOC-002", "DOC-001"],
     "labels": {"DOC-001": {"strict": [], "corrected": ["1. 목적"]}}},
]
GOLD_QUOTES = {"G1#1#DOC-001": ["함량 시험 결과 98.7%로 기준 95.0~105.0%를 충족하였다."],
               "G1#2#DOC-001": ["이 보고서는 CHG-2507 변경의 Validation 결과를 정리한다."]}
GOLD_PAGES = {"G1#1#DOC-001": [2], "G1#2#DOC-001": [1]}
REPLIES = {"원자재 변경 Validation Report": GOOD, "Stability 보고서": NONE}
TWO = answer([("R1", "함량", "FOUND", [5]), ("R2", "목적", "FOUND", [3])],
             [("함량 시험 결과는 98.7%입니다.", ["R1"], [5]), ("이 보고서는 CHG-2507 변경의 Validation 결과를 정리합니다.", ["R2"], [3])])
BAD = answer([("R1", "함량", "FOUND", [5])], [("함량 시험 결과는 99.9%입니다.", ["R1"], [5])])


def page_source(ref):
    return PAGES[ref]


def run(items=ITEMS, replies=REPLIES, **kw):
    return run_eval(items, DocumentFocusService(FakeBackend(replies)), CHUNKS, page_source, gold_quotes=GOLD_QUOTES,
                    gold_pages=GOLD_PAGES, **kw)


def test_runs_the_production_service_once_per_document_with_frozen_top5():
    be = FakeBackend(REPLIES)
    out = run_eval(ITEMS, DocumentFocusService(be), CHUNKS, page_source, gold_quotes=GOLD_QUOTES)
    assert len(be.calls) == 4 and len(out["rows"]) == 4 and len(out["top5_wall_ms"]) == 2
    first = out["rows"][0]
    assert (first["status"], first["sources"], first["evidence_lines"], first["evidence_sections"]) == \
        ("ANSWERED", [["4. 세부 결과", 2]], [5], ["4. 세부 결과"])
    assert first["evidence_hit"] is True and first["requirements"][0]["status"] == "FOUND"


def test_metrics_cover_evidence_sources_pages_and_requirements():
    out = run()
    m = metrics(out["rows"], out["top5_wall_ms"], price_in_per_m=1.0, price_out_per_m=10.0)
    assert (m["labelled_pairs"], m["strict_pairs"], m["gold_quote_pairs"]) == (2, 1, 2)
    assert m["gold_evidence_coverage"] == {"n": 1, "of": 2, "rate": 0.5}  # item 2 정답 근거는 '1. 목적' 줄
    assert m["source_section_recall_corrected"]["n"] == 1 and m["source_section_recall_strict"] == {"n": 1, "of": 1, "rate": 1.0}
    assert m["source_page_recall"] == {"n": 1, "of": 2, "rate": 0.5} and m["source_section_precision"] == 0.5
    assert m["screen_correct_auto"]["n"] == 1 and m["requirement_fill"] == 0.5  # FOUND 1/1 두 건 + NOT_FOUND 0/1 두 건
    assert set(m["needs_human_labels"]) == {"groundedness", "relevance", "completeness", "identifier_accuracy",
                                            "source_consistency", "validator_verdict"}
    assert m["cost_usd"] == round(4 * 1200 / 1e6 + 4 * 80 * 10 / 1e6, 4)


def test_two_section_answer_is_counted_with_both_sources():
    out = run(ITEMS[1:], {**REPLIES, "원자재 변경 Validation Report": TWO})
    r = next(x for x in out["rows"] if x["doc_key"] == "DOC-001")
    assert r["sources"] == [["1. 목적", 1], ["4. 세부 결과", 2]] and r["evidence_hit"] is True
    m = metrics(out["rows"], out["top5_wall_ms"])
    assert m["source_section_recall_corrected"]["n"] == 1 and m["source_section_precision"] == 0.5
    assert m["sources_per_answer"] == 2.0


def test_unverified_keeps_model_evidence_but_not_the_screen_result():
    out = run(ITEMS[:1], {**REPLIES, "원자재 변경 Validation Report": BAD})
    r = out["rows"][0]
    assert (r["status"], r["reason"], r["summary"], r["raw_summary"]) == ("UNVERIFIED", "UNSUPPORTED_FACT", None, "함량 시험 결과는 99.9%입니다.")
    m = metrics(out["rows"], out["top5_wall_ms"])
    assert m["gold_evidence_coverage"]["n"] == 1 and m["source_section_recall_corrected"]["n"] == 0
    assert m["auto_unsupported_claim_docs"] == {"n": 1, "of": 1, "rate": 1.0}


def test_evidence_hit_rules():
    gold = ["효과성은 후속 3개 RM-17 입고 Lot에 대한 라벨 대조 기록 완전성을 기준으로 확인한다. 이 패키지는 합성 문서다."]
    assert evidence_hit("효과성은 후속 3개 RM-17 입고 Lot에 대한 라벨 대조 기록\n완전성을 기준으로 확인한다.", gold) is True
    assert evidence_hit("효과성 확인은 조치가 수행됐다는 사실과 재발 방지 효과를 분리한다.", gold) is False
    assert evidence_hit("수분 NMT 0.50% 0.18% Pass", ["시험 항목 수분 NMT 0.50% 0.18% Pass 표의 값"]) is True
    assert evidence_hit("Pass", gold) is False and evidence_hit(None, gold) is False and evidence_hit("x", []) is None


def test_budget_stops_before_the_next_item():
    be = FakeBackend(REPLIES)
    out = run_eval(ITEMS, DocumentFocusService(be), CHUNKS, page_source, budget=lambda rows: not rows)
    assert out["stopped"] == "budget reached before item 2" and len(be.calls) == 2


def test_external_backend_without_approval_sends_nothing():
    be = FakeBackend(REPLIES, runs_locally=False)
    out = run_eval(ITEMS, DocumentFocusService(be), CHUNKS, page_source)
    assert be.calls == [] and {r["reason"] for r in out["rows"]} == {"EXTERNAL_DOC_TRANSFER_BLOCKED"}
    assert metrics(out["rows"], out["top5_wall_ms"])["called"] == 0


def test_unknown_document_key_fails_and_only_selects_named_items():
    with pytest.raises(ValueError, match="not in the corpus"):
        run([{**ITEMS[0], "top5": ["DOC-404"]}])
    assert set(documents_by_key(CHUNKS)) == {"DOC-001", "DOC-002"}
    assert [i["item_no"] for i in select_items(ITEMS, "G1#2, G1#1")] == [1, 2]
    with pytest.raises(SystemExit, match="unknown items"):
        select_items(ITEMS, "G9#1")


def test_dry_run_counts_prompt_size_without_a_model():
    be = DryRunBackend()
    out = run_eval(ITEMS, DocumentFocusService(be), CHUNKS, page_source)
    assert len(be.prompt_chars) == 4 and {r["status"] for r in out["rows"]} == {"NO_EVIDENCE"}
    assert estimate_usd([1000, 1000], 1.0, 400, 1.0, 10.0) == round(2000 / 1e6 + 800 * 10 / 1e6, 4)


def test_compare_refuses_runs_with_different_inputs():
    out = run()
    meta = {"label": "a", "input_sha256": "x", "prompt_version": "p", "corpus_fingerprint": "c", "schema": "s"}
    a = {"meta": meta, "metrics": metrics(out["rows"], out["top5_wall_ms"]), "rows": out["rows"]}
    assert compare(a, {**a, "meta": {**meta, "label": "b"}})["same_evidence_sections"] == 2
    with pytest.raises(ValueError, match="prompt_version"):
        compare(a, {**a, "meta": {**meta, "prompt_version": "document-focus-v2.1.1"}})


def test_review_sheet_has_every_document_in_priority_order_and_stays_unreviewed():
    sheet = review_rows(run(replies={**REPLIES, "원자재 변경 Validation Report": BAD})["rows"])
    assert [(r["review_priority"], r["action_item"], r["doc_key"]) for r in sheet] == [
        ("P1", "G1#1", "DOC-001"), ("P2", "G1#2", "DOC-001"), ("P5", "G1#1", "DOC-002"), ("P5", "G1#2", "DOC-002")]
    assert sheet[0]["auto_requirements"].startswith("[FOUND] 함량") and "← ['R1'] L[5]" in sheet[0]["auto_sentences"]
    assert all(r[k] == "UNREVIEWED" for r in sheet for k in
               ("groundedness", "relevance", "completeness", "identifier_accuracy", "source_consistency", "validator_verdict"))
    m = review_metrics(sheet)
    assert m["shown_summaries"] == 0 and m["blocks_unreviewed"] == 2  # 아무도 검토 안 했으니 정확도 없음


def test_review_metrics_count_only_cells_a_person_filled():
    sheet = review_rows(run(ITEMS[:1])["rows"])
    shown = next(r for r in sheet if r["auto_summary_shown"] == "Y")
    filled = [{**shown, "groundedness": "PASS", "relevance": "FAIL", "completeness": "PASS", "identifier_accuracy": "PASS",
               "source_consistency": "PASS"}, {**shown, "groundedness": "NA"}]
    m = review_metrics(filled)
    assert m["shown_groundedness"] == {"pass": 1, "reviewed": 1, "rate": 1.0, "unreviewed": 0}
    assert m["shown_relevance"]["rate"] == 0.0 and m["shown_all_criteria_pass"] == {"pass": 0, "reviewed": 1}


def test_build_input_and_gold_files_copy_existing_labels_only():
    source = {"session": "s", "items": [{"candidate_id": "G1", "item_no": 1, "request_text": "질문",
                                        "gold": [{"doc_id": "DOC-001", "page": 3, "quote": "본문 인용 …"},
                                                 {"doc_id": "DOC-009", "page": 1, "quote": "라벨 없는 문서 인용"}]}]}
    sections = {"rows": [{"candidate_id": "G1", "item_no": 1, "split": "dev38", "top5": ["DOC-001", "DOC-009"],
                          "gold": [{"doc": "DOC-001", "sections_strict": ["(none)"], "sections_corrected": ["(none)", "2. 요청"]},
                                   {"doc": "DOC-009", "sections_strict": [], "sections_corrected": []}]}]}
    out = build_input.build(source, sections)
    assert out["items"][0]["labels"] == {"DOC-001": {"strict": [None], "corrected": [None, "2. 요청"]}}
    assert "본문 인용" not in json.dumps(out, ensure_ascii=False)
    assert build_input.build_gold_quotes(source, out)["quotes"] == {"G1#1#DOC-001": ["본문 인용 …"]}
    assert build_input.build_gold_pages(source, out)["pages"] == {"G1#1#DOC-001": [3]}


def test_metrics_flag_documents_near_the_local_qwen_context_limit():
    out = run()
    rows = [{**r, "input_tokens": 7700} if i == 0 else r for i, r in enumerate(out["rows"])]
    t = metrics(rows, out["top5_wall_ms"])["tokens"]
    assert (t["max_input"], t["near_local_context_limit"]) == (7700, 1)
