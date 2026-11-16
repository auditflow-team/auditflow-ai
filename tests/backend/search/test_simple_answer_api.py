"""EA replacement: real adapter/validator/API, deterministic local model double."""
import json
import hashlib
from pathlib import Path
from dataclasses import replace
from types import SimpleNamespace

import pytest

from rag_service.answer import Completion, answer_generator_from_env
from rag_service.simple_answer import CONTRACT, SimpleAnswerGenerator
from rag_focus_eval.simple import focus_simple as F
from rag_step2.scope import Scope
from test_search_answer_api import (A, B, C, CORPUS, FACT, HEADERS, KEYS, PAGES,
                                    FakeRouter, answer_service, body, client, item, search_service)


class Backend:
    runs_locally, model = True, "qwen3:8b"

    def __init__(self, raw=None):
        self.calls = []
        self.raw = raw

    def complete(self, system, user, schema):
        self.calls.append((system, user, schema))
        no = next(int(line.split(' | ')[0][1:]) for line in user.splitlines() if FACT in line)
        raw = self.raw if self.raw is not None else {
            "has_related_content": True, "summary_sentences": [{"text": FACT, "evidence_lines": [no]}]}
        return Completion(json.dumps(raw, ensure_ascii=False), model=self.model)


def test_factory_selects_frozen_simple_without_network():
    gen = answer_generator_from_env({"EVIDENCE_ANSWER_LOCAL_URL": "http://localhost:11434"})
    assert isinstance(gen, SimpleAnswerGenerator)
    assert F.contract_fingerprint() == CONTRACT
    assert gen.backend.options == {"num_ctx": 16384, "num_predict": 1500, "temperature": 0}
    assert gen.backend._inner.timeout_s == 600


def test_copied_prompt_validator_and_dependencies_are_frozen():
    root = Path(__file__).resolve().parents[3]
    manifest = json.loads((root / 'ai/rag_focus_eval/simple/production_freeze.json').read_text(encoding='utf-8'))
    assert manifest['contract'] == F.contract_fingerprint() == CONTRACT
    for name, expected in manifest['files'].items():
        data = (root / name).read_bytes().replace(b'\r\n', b'\n')
        assert hashlib.sha256(data).hexdigest() == expected, name


def test_api_contract_top5_full_body_acl_scope_and_event():
    it, backend, events = item(), Backend(), []
    svc = search_service(it)
    plain = client(search=svc).post('/api/v1/search', json=body(it), headers=HEADERS).json()
    response = client(answer=answer_service(svc, FakeRouter(), SimpleAnswerGenerator(backend), events)).post(
        '/api/v1/search/answer', json=body(it), headers=HEADERS)
    assert response.status_code == 200
    data = response.json()
    assert set(data) == KEYS and data['hits'] == plain['hits']
    assert data['answer_status'] == 'ANSWERED'
    assert data['claims'][0]['statement'] == FACT
    cite = data['citations'][0]
    assert cite['document']['document_id'] == str(A.ref.document_id)
    assert cite['document']['version'] == A.ref.version and cite['document']['sha256'] == A.ref.sha256
    assert cite['page'] == 2 and cite['quote'] == FACT
    assert len(events) == 1 and events[0]['answer_prompt_version'] == F.PROMPT_VERSION
    assert len(backend.calls) == 1
    system, user, schema = backend.calls[0]
    assert system == F.SYSTEM_PROMPT and schema == F.schema()
    assert 'CHG-2507 변경 승인 기록' in user and FACT in user
    assert 'CHG-2508' not in user and '비공개' not in user


@pytest.mark.parametrize('raw', [
    {"has_related_content": False, "summary_sentences": []},
    {"has_related_content": True, "summary_sentences": [{"text": '변경 승인일 2025-09-01', "evidence_lines": [4]}]},
    {"has_related_content": True, "summary_sentences": [{"text": FACT, "evidence_lines": [999]}]},
])
def test_unrelated_or_invalid_sentences_never_reach_api(raw):
    it = item()
    response = client(answer=answer_service(search_service(it), FakeRouter(), SimpleAnswerGenerator(Backend(raw)))).post(
        '/api/v1/search/answer', json=body(it), headers=HEADERS)
    data = response.json()
    assert data['answer_status'] == 'NO_EVIDENCE'
    assert data['claims'] == data['citations'] == [] and data['grounded_answer'] is None


def test_document_search_never_calls_summary_backend():
    it, backend = item(), Backend()
    result = client(answer=answer_service(search_service(it), FakeRouter('DOCUMENT_SEARCH'),
                                        SimpleAnswerGenerator(backend))).post(
        '/api/v1/search/answer', json=body(it), headers=HEADERS)
    assert result.json()['answer_status'] == 'NOT_REQUESTED' and not backend.calls


def test_exact_ref_and_scope_are_checked_before_model():
    backend = Backend()
    gen = SimpleAnswerGenerator(backend)
    for ref, scope in [(replace(A.ref, version='wrong'), Scope()), (A.ref, Scope(change_number='CHG-9999'))]:
        out = gen.generate_documents('질문', CORPUS.chunks, PAGES.get,
                                     [SimpleNamespace(document=ref, title=A.title)],
                                     {A.ref.document_id}, scope)
        assert out.status == 'UNAVAILABLE' and not backend.calls


def test_wrong_lot_and_date_value_association_are_held():
    from rag_service.document_focus import Section, build_lines
    lines = build_lines([Section('S1', None, 1, 1,
                                'Lot L-2508\n혼합 시간 목표 45분 실제 47분\n승인일 2025-07-18 적용일 2025-08-04')])
    pages = [SimpleNamespace(page=1, text='\n'.join(x.text for x in lines))]
    for text, nos in [('혼합 시간 실제는 47분입니다.', [2]),
                      ('L-2507 혼합 시간 실제는 47분입니다.', [2]),
                      ('승인일은 2025-08-04입니다.', [3])]:
        raw = {'has_related_content': True, 'summary_sentences': [{'text': text, 'evidence_lines': nos}]}
        assert F.validate(raw, lines, pages, 'L-2507 혼합 시간과 승인일은?').status == F.UNVERIFIED


def test_multiple_pages_keep_all_sources_and_drop_unsupported_sentence():
    from rag_step2.corpus import CorpusChunk
    backend = Backend()
    backend.complete = lambda *args: Completion(json.dumps({
        'has_related_content': True, 'summary_sentences': [
            {'text': '승인일 2025-07-18 적용일 2025-08-04', 'evidence_lines': [1, 2]},
            {'text': '승인일 2099-01-01', 'evidence_lines': [1]}]}, ensure_ascii=False))
    chunks = (CorpusChunk(A, 0, 1, 1, '승인 기록', '승인일 2025-07-18', ''),
              CorpusChunk(A, 1, 2, 2, '적용 기록', '적용일 2025-08-04', ''))
    pages = [SimpleNamespace(page=1, text=chunks[0].text), SimpleNamespace(page=2, text=chunks[1].text)]
    out = SimpleAnswerGenerator(backend).generate_documents(
        '승인일과 적용일은?', chunks, lambda ref: pages,
        [SimpleNamespace(document=A.ref, title=A.title)], {A.ref.document_id}, Scope())
    assert out.status == 'ANSWERED'
    assert [c.page for c in out.citations] == [1, 2]
    assert [c.quote for c in out.citations] == [p.text for p in pages]
    assert all(c.document == A.ref for c in out.citations) and '2099' not in out.text
    assert {c.citation_id for c in out.claims} == {c.citation_id for c in out.citations}


def test_wrong_page_source_holds_summary():
    out = SimpleAnswerGenerator(Backend()).generate_documents(
        '승인일은?', CORPUS.chunks, lambda ref: [SimpleNamespace(page=2, text='다른 문서 원문')],
        [SimpleNamespace(document=A.ref, title=A.title)], {A.ref.document_id}, Scope())
    assert out.status == 'NO_EVIDENCE' and not out.citations


def test_document_failure_does_not_hide_other_verified_document():
    backend = Backend()
    good_complete = backend.complete

    def complete(system, user, schema):
        if FACT not in user:
            raise RuntimeError('model failed')
        return good_complete(system, user, schema)

    backend.complete = complete
    out = SimpleAnswerGenerator(backend).generate_documents(
        '승인일은?', CORPUS.chunks, PAGES.get,
        [SimpleNamespace(document=d.ref, title=d.title) for d in [A, B]],
        {A.ref.document_id, B.ref.document_id}, Scope())
    assert out.status == 'ANSWERED' and {c.document for c in out.citations} == {A.ref}
    assert out.meta['document_statuses'] == ['SUMMARY', 'UNAVAILABLE']
