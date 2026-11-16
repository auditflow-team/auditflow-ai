"""Run inside the existing isolated backend, read-only SQL verification only."""
import hashlib
import json
import os
from pathlib import Path

from sqlalchemy import create_engine, text
from rag_service.answer import answer_generator_from_env
from rag_service.simple_answer import SimpleAnswerGenerator

ROOT = Path('/artifacts')


def main():
    results = []
    generator = answer_generator_from_env()
    assert isinstance(generator, SimpleAnswerGenerator)
    engine = create_engine(os.environ['DATABASE_URL'], hide_parameters=True)
    with engine.connect() as connection:
        connection.execute(text('SET TRANSACTION READ ONLY'))
        for path in sorted(ROOT.glob('http-*.json')):
            data = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(data, dict) or 'audit_request_id' not in data:
                continue
            extraction = connection.execute(text("SELECT payload FROM audit_events WHERE entity_id=:id AND event_type='ACTION_ITEMS_EXTRACTED'"),
                                            {'id': data['audit_request_id']}).scalar_one()
            assert extraction['status'] == 'OK' and extraction['prompt_version'] == 'action-item-extraction/v3'
            case = {'case': data['case'], 'extraction': extraction, 'items': []}
            for call in data['calls']:
                if '/auto-search' not in call['path'] or call.get('status') != 200:
                    continue
                answer = call['response']
                item = connection.execute(text('SELECT request_text, status FROM action_items WHERE id=:id'),
                                          {'id': answer['action_item_id']}).mappings().one()
                assert item['request_text'] == answer['request_text'] and item['status'] == 'ASSIGNED'
                events = list(connection.execute(text("SELECT event_type,payload FROM audit_events WHERE entity_id=:id AND event_type IN ('SEARCH_EXECUTED','EVIDENCE_ANSWER_GENERATED') ORDER BY id"),
                                                 {'id': answer['action_item_id']}).mappings())
                searches = [r for r in events if r['event_type'] == 'SEARCH_EXECUTED']
                answers = [r for r in events if r['event_type'] == 'EVIDENCE_ANSWER_GENERATED']
                assert len(searches) == 2 and len(answers) == int(answer['route'] == 'EVIDENCE_ANSWER')
                assert all(r['payload']['query_text'] == answer['request_text'] for r in searches)
                expected = [h['document'] for h in answer['hits']]
                assert all(r['payload']['hits'] == expected for r in searches)
                if answers:
                    payload = answers[0]['payload']
                    assert payload['router_model'] == 'jev-1.14.0' and payload['route_source'] == 'jev'
                    assert payload['answer_prompt_version'] == 'document-focus-simple-1'
                    assert payload['answer_model'].startswith('qwen3:8b@sha256:')
                    assert payload['answer_status'] == answer['answer_status']
                    if answer['grounded_answer']:
                        assert payload['answer_sha256'] == hashlib.sha256(answer['grounded_answer'].encode()).hexdigest()
                body = []
                for hit in answer['hits']:
                    d = hit['document']
                    row = connection.execute(text('SELECT doc_key,version,sha256,title FROM documents WHERE id=:id'),
                                             {'id': d['document_id']}).mappings().one()
                    assert row['version'] == d['version'] and row['sha256'] == d['sha256'] and row['title'] == hit['title']
                    counts = connection.execute(text('SELECT count(*),coalesce(sum(length(text)),0) FROM document_chunks WHERE document_id=:id AND document_sha256=:sha AND embedding_model=:model AND chunker_version=:chunker'),
                                                {'id': d['document_id'], 'sha': d['sha256'],
                                                 'model': os.environ['SEARCH_CORPUS_MODEL_TAG'],
                                                 'chunker': os.environ['SEARCH_CORPUS_CHUNKER_VERSION']}).one()
                    body.append({'document_id': d['document_id'], 'doc_key': row['doc_key'], 'chunk_count': counts[0], 'body_chars': counts[1]})
                if answers:
                    run = next(t for t in data['trace'] if t['kind'] == 'simple_run')
                    assert len(run['hits']) == len(body)
                    for db, passed in zip(body, run['hits']):
                        assert db['document_id'] == passed['document']['document_id']
                        assert db['chunk_count'] == passed['chunk_count'] and db['body_chars'] == passed['body_chars']
                case['items'].append({'id': answer['action_item_id'], 'search_events': len(searches),
                                      'answer_events': len(answers), 'answer_event': answers[0]['payload'] if answers else None,
                                      'exact_full_body_counts': body})
            results.append(case)
        connection.rollback()
    output = {'read_only_sql': True, 'factory': type(generator).__name__, 'cases': results, 'all_checks_passed': True}
    path = ROOT / 'db-verification.json'
    assert not path.exists(), 'Refusing to overwrite prior verification'
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    print(json.dumps({'cases': len(results), 'factory': type(generator).__name__, 'all_checks_passed': True}))


if __name__ == '__main__':
    main()
