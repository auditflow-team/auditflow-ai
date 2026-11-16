"""Opt-in real Ollama EA API smoke: RUN_QWEN_E2E=true.

Real SearchService/B0 over the isolated fixture corpus, real simple-1.1/Qwen;
ACL/Action Item store/Jev are local doubles. Never calls external APIs or DB.
"""
import os

import pytest

from rag_service.answer import answer_generator_from_env
from test_search_answer_api import (FACT, HEADERS, PAGES, FakeRouter, answer_service,
                                    body, client, item, search_service)


@pytest.mark.skipif(os.environ.get('RUN_QWEN_E2E') != 'true', reason='explicit real Ollama opt-in')
def test_real_qwen_ea_api():
    it, events = item(), []
    gen = answer_generator_from_env({'EVIDENCE_ANSWER_LOCAL_URL': 'http://127.0.0.1:11434'})
    svc = search_service(it)
    plain = client(search=svc).post('/api/v1/search', json=body(it), headers=HEADERS).json()
    response = client(answer=answer_service(svc, FakeRouter(), gen, events)).post(
        '/api/v1/search/answer', json=body(it), headers=HEADERS)
    assert response.status_code == 200
    data = response.json()
    assert data['hits'] == plain['hits'] and data['answer_status'] == 'ANSWERED', data
    assert len(events) == 1 and events[0]['answer_model'].startswith('qwen3:8b@sha256:')
    assert '2025-07-18' in data['grounded_answer'] and '2025-08-04' in data['grounded_answer']
    assert '2025-09-01' not in data['grounded_answer']
    for c in data['citations']:
        ref = next(r for r in PAGES if str(r.document_id) == c['document']['document_id'])
        page = next(p for p in PAGES[ref] if p.page == c['page'])
        assert c['quote'] in ' '.join(page.text.split())
        assert FACT in ' '.join(page.text.split())
