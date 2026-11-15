"""Document Focus Simple — 가짜 문서·백엔드만, 호출 없음. v4 테스트 픽스처를 재사용합니다.

확인: 스키마는 관련 유무 + 문장(텍스트·근거 줄)뿐 / 관련 없음 → 고정 문구·출처 없음 / 문장 단위 검증(실패 문장만 제외) /
문장별 출처를 서버가 정함(여러 소제목) / 다른 Lot 문서는 그 Lot을 밝혀야 함 / 역할 규칙으로 막지 않음 / 승인 없이 외부 호출 안 함 /
동결 입력과 다르면 호출 안 함 / 평가기 분모.
"""

import json

from rag_focus_eval.simple import evaluate_simple as E
from rag_focus_eval.simple import focus_simple as F
from rag_service.answer import UNAVAILABLE, Completion
from test_focus_v4 import ALL_CHUNKS, DA, DB, DC, DD, PA, PB, PC, PD, PAGES, Q_MIX, lines_of, ref


def raw(*sents, related=True):
    return {"has_related_content": related, "summary_sentences": [{"text": t, "evidence_lines": ls} for t, ls in sents]}


def test_schema_is_minimal():
    s = F.schema()["json_schema"]["schema"]
    assert s["required"] == ["has_related_content", "summary_sentences"]
    assert set(s["properties"]["summary_sentences"]["items"]["properties"]) == {"text", "evidence_lines"}
    blob = json.dumps(s)
    assert "role" not in blob and "section" not in blob and "page" not in blob


def test_no_related_message_and_no_sources():
    v = F.validate(raw(related=False), lines_of(DD), PD, "질문")
    assert (v.status, v.message, v.sentences, v.sources) == (F.NO_RELATED, "이 문서에서 요청과 관련된 내용을 찾을 수 없습니다.", (), ())


def test_contradictory_or_empty_related_is_not_shown():
    assert F.validate(raw(("포장 수량은 1200개입니다.", [6]), related=False), lines_of(DA), PA, Q_MIX).status == F.UNVERIFIED
    assert F.validate(raw(), lines_of(DA), PA, Q_MIX).reason == "RELATED_WITHOUT_SUMMARY"
    assert F.validate({"x": 1}, lines_of(DA), PA, Q_MIX).reason == "INVALID_OUTPUT"


def test_summary_with_per_sentence_sources_across_sections():
    v = F.validate(raw(("혼합 시간 목표는 45분, 실제는 51분입니다.", [4]), ("포장 수량은 1200개입니다.", [6])), lines_of(DA), PA,
                   "L-2507 혼합 시간과 포장 수량은?")
    assert v.status == F.SUMMARY and not v.partial
    assert [s["sources"] for s in v.sentences] == [[["3. 혼합 공정", 2]], [["4. 포장", 3]]]
    assert v.sources == (["3. 혼합 공정", 2], ["4. 포장", 3])


def test_failing_sentence_dropped_others_shown():
    v = F.validate(raw(("혼합 시간 목표는 45분, 실제는 51분입니다.", [4]), ("혼합 시간 목표는 40분입니다.", [4])), lines_of(DA), PA, Q_MIX)
    assert v.status == F.SUMMARY and v.partial and len(v.sentences) == 1
    assert v.dropped[0]["reason"] == "UNSUPPORTED_FACT" and "40분" not in v.message


def test_all_sentences_failing_not_shown():
    v = F.validate(raw(("혼합 시간 목표는 40분입니다.", [4])), lines_of(DA), PA, Q_MIX)
    assert (v.status, v.reason, v.sources) == (F.UNVERIFIED, "ALL_SENTENCES_FAILED", ())
    assert v.message == F.UNVERIFIED_MESSAGE


def test_other_lot_summary_must_name_its_lot():
    bad = F.validate(raw(("혼합 시간 목표는 45분, 실제는 47분입니다.", [4])), lines_of(DB), PB, Q_MIX)
    assert (bad.status, bad.dropped[0]["reason"]) == (F.UNVERIFIED, "TARGET_NOT_STATED")
    ok = F.validate(raw(("L-2508 제조기록의 혼합 시간 목표는 45분, 실제는 47분입니다.", [2, 4])), lines_of(DB), PB, Q_MIX)
    assert ok.status == F.SUMMARY  # 다른 대상이어도 그 대상을 밝히면 관련 내용으로 요약 가능


def test_reference_like_document_is_summarized_without_role_rules():
    v = F.validate(raw(("효과성 기준은 연속 3개 Lot 불일치 0건으로 정한다.", [3])), lines_of(DD), PD, "라벨 불일치 CAPA 효과성 기준은?")
    assert v.status == F.SUMMARY


def test_value_type_and_checkbox_and_superseded_checks_apply():
    assert F.validate(raw(("현행 문서 효력일은 2023-04-01이고 현재 상태는 2025-12-31 종료입니다.", [2, 3])), lines_of(DC), PC,
                      "효력일은?").dropped[0]["reason"] == "SUPERSEDED_AS_CURRENT"
    assert F.validate(raw(("혼합 시간 실제는 45분입니다.", [4])), lines_of(DA), PA, Q_MIX).status == F.UNVERIFIED  # 목표값을 실제값으로


def test_v1_1_header_identifier_supports_code_only():
    # G104 DOC-107 유형: 문장에 문서 머리말의 Lot을 붙이고 근거 줄은 값 줄만
    v = F.validate(raw(("L-2507 제조기록의 혼합 시간 목표는 45분, 실제는 51분입니다.", [4])), lines_of(DA), PA, Q_MIX)
    assert v.status == F.SUMMARY
    # 문서에 없는 질문 코드는 여전히 근거 없음
    bad = F.validate(raw(("L-2999 혼합 시간 목표는 45분입니다.", [4])), lines_of(DA), PA, "L-2999 혼합 시간은?")
    assert bad.status == F.UNVERIFIED
    # 머리말 식별자를 허용해도 숫자는 근거 줄로 검사
    num = F.validate(raw(("L-2507 혼합 시간 목표는 40분입니다.", [4])), lines_of(DA), PA, Q_MIX)
    assert num.dropped[0]["reason"] == "UNSUPPORTED_FACT"


def test_superseded_not_applicable_field_is_not_old_version():
    from types import SimpleNamespace
    ln = F.Line(1, SimpleNamespace(section_path=None, label="h"), "현재 상태 승인 이전 유효기간 종료 해당 없음", False)
    assert F.superseded_marker([ln]) is None


class FakeBackend:
    def __init__(self, reply, *, runs_locally=True):
        self.reply, self.runs_locally, self.model, self.calls = reply, runs_locally, "fake", []

    def complete(self, system, user, schema):
        self.calls.append(user)
        return Completion(json.dumps(self.reply, ensure_ascii=False), "stop", None, "fake", 10, 5)


def hit(d):
    return E.Hit(d.ref, d.title, d.doc_key)


def test_service_blocks_external_and_unfrozen_and_keeps_all_documents():
    be = FakeBackend(raw(("혼합 시간 목표는 45분, 실제는 51분입니다.", [4])), runs_locally=False)
    out = F.Service(be).run(ALL_CHUNKS, lambda r: PAGES[r], Q_MIX, [hit(DA)], {ref(201).document_id})
    assert (out[0].status, out[0].reason, be.calls) == (UNAVAILABLE, "EXTERNAL_DOC_TRANSFER_BLOCKED", [])
    be2 = FakeBackend(raw(("혼합 시간 목표는 45분, 실제는 51분입니다.", [4])))
    svc = F.Service(be2, expected_prompts={("I#1", DA.doc_key): "0" * 64})
    assert svc.run(ALL_CHUNKS, lambda r: PAGES[r], Q_MIX, [hit(DA)], {ref(201).document_id}, item_id="I#1")[0].reason == "PROMPT_NOT_FROZEN"
    assert be2.calls == []
    svc2 = F.Service(be2)
    res = svc2.run(ALL_CHUNKS, lambda r: PAGES[r], Q_MIX, [hit(DA), hit(DB), hit(DD)],
                   {ref(201).document_id, ref(202).document_id, ref(204).document_id})
    assert len(res) == 3 and res[0].status == F.SUMMARY


def test_coverage_metrics_denominators():
    labels = {("I#1", "A"): {"related": True, "confidence": "H"}, ("I#1", "B"): {"related": True, "confidence": "M"},
              ("I#1", "C"): {"related": False, "confidence": "H"}, ("I#1", "D"): {"related": False, "confidence": "H"}}
    row = lambda d, st: {"item": "I#1", "doc_key": d, "status": st}
    m = E.coverage_metrics([row("A", F.SUMMARY), row("B", F.UNVERIFIED), row("C", F.NO_RELATED), row("D", F.SUMMARY)], labels)
    assert m["ALL"]["related_summarized"] == {"n": 1, "of": 2, "rate": 0.5}
    assert m["ALL"]["related_not_summarized_breakdown"] == {F.NO_RELATED: 0, F.UNVERIFIED: 1}
    assert m["ALL"]["not_related_correct_hold"]["n"] == 1 and m["ALL"]["not_related_summarized"]["n"] == 1
    assert m["H"]["documents"] == 3


def test_judge_metrics_counts_only_filled():
    j = [{"final": "PASS", "label_related": "Y", "fact_accuracy": "PASS", "target_attribution": "NA"},
         {"final": "FAIL", "label_related": "Y", "fact_accuracy": "PASS", "target_attribution": "FAIL"},
         {"final": "UNREVIEWED"}]
    m = E.judge_metrics(j, related_total=10)
    assert m["summary_accuracy_shown"] == {"n": 1, "of": 2, "rate": 0.5} and m["target_misattribution"] == 1
    assert m["related_accurate_summary_among_all_related"] == {"n": 1, "of": 10, "rate": 0.1} and m["unreviewed"] == 1


def test_snapshot_round_trip_gives_same_lines_pages_and_prompt(tmp_path):
    from rag_focus_eval.simple import snapshot as SN
    items = [{"top5": [DA.doc_key, DB.doc_key]}]
    snap = SN.export_snapshot(items, ALL_CHUNKS, lambda r: PAGES[r], fingerprint="fp", model_tag="tag", chunker_version="cv")
    p = tmp_path / "snap.json"
    p.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
    chunks, pages, cfg, info = SN.load_snapshot(p)
    assert (info.fingerprint, cfg.model_tag, cfg.chunker_version) == ("fp", "tag", "cv")
    for d in (DA, DB):
        a, b = lines_of(d), F.build_lines(F.build_sections(chunks, d.ref))
        assert [(x.line_no, x.text, x.heading, x.section.section_path) for x in a] == [(x.line_no, x.text, x.heading, x.section.section_path) for x in b]
        assert [(x.page, x.text) for x in PAGES[d.ref]] == [(x.page, x.text) for x in pages(d.ref)]
        assert F.user_message(Q_MIX, d.title, a) == F.user_message(Q_MIX, d.title, b)
