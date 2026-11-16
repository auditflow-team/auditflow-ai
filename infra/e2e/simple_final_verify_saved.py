"""Independently verify saved real HTTP responses without rerunning models."""
import argparse
import hashlib
import json
from pathlib import Path
import urllib.parse
import urllib.request

from app.api.search import SearchAnswerOut
from pdf_parser.extract import extract_page_texts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reports', type=Path, nargs='+')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    output = []
    for path in args.reports:
        saved = json.loads(path.read_text(encoding='utf-8'))
        trace = saved['trace']
        assert not any(t['kind'] == 'legacy_generator_called' for t in trace)
        rows = []
        for call in saved['calls']:
            if '/auto-search' not in call['path'] or call.get('status') != 200:
                continue
            answer = call['response']
            SearchAnswerOut.model_validate(answer)
            qsha = hashlib.sha256(answer['request_text'].encode()).hexdigest()
            route_index = next(i for i, t in enumerate(trace) if t['kind'] == 'jev' and t['query_sha256'] == qsha)
            observation = trace[route_index:]
            next_route = next((i for i, t in enumerate(observation[1:], 1) if t['kind'] == 'jev'), len(observation))
            observation = observation[:next_route]
            assert observation[0]['source'] == 'jev' and observation[0]['model'] == 'jev-1.14.0'
            row = {'item': answer['action_item_id'], 'request_text': answer['request_text'],
                   'route': answer['route'], 'answer_status': answer['answer_status'], 'elapsed_ms': call['elapsed_ms'],
                   'jev_ms': observation[0]['latency_ms'], 'claims': len(answer['claims']),
                   'citations': len(answer['citations']), 'documents': [], 'checks': []}
            if answer['route'] == 'DOCUMENT_SEARCH':
                assert answer['answer_status'] == 'NOT_REQUESTED' and not answer['claims'] and not answer['citations']
                assert not any(t['kind'] == 'simple_run' for t in observation)
                row['checks'] = ['real Jev DS', 'no Qwen call', 'schema valid']
                rows.append(row)
                continue
            run = next(t for t in observation if t['kind'] == 'simple_run')
            docs = [t for t in observation if t['kind'] == 'document_result']
            assert run['contract'] == 'b86ace6574de1d8c' and len(docs) == len(answer['hits']) == 5
            assert [x['document'] for x in run['hits']] == [x['document'] for x in answer['hits']]
            factory = next(t for t in observation if t['kind'] == 'simple_answer')
            row['generator_ms'] = factory['elapsed_ms']
            row['model'] = factory['model']
            refs = [h['document'] for h in answer['hits']]
            cites = {c['citation_id']: c for c in answer['citations']}
            assert all(c['citation_id'] in cites for c in answer['claims'])
            assert all(c['document'] in refs for c in cites.values())
            confirmed = next(c['response'] for c in saved['calls'] if c['path'] == f"/action-items/{answer['action_item_id']}/confirm")
            headers = {'X-Actor-Id': confirmed['assignee_id'], 'X-Actor-Role': 'ASSIGNEE'}
            pdfs = {}
            for hit, result, body in zip(answer['hits'], docs, run['hits']):
                assert body['chunk_count'] > 0 and body['body_chars'] > 0
                assert (result['model'] or '').startswith('qwen3:8b@sha256:')
                returned = [c['statement'] for c in answer['claims'] if cites[c['citation_id']]['document'] == hit['document']]
                kept = [s['text'] for s in result['sentences']]
                assert all(s in kept for s in returned)
                if result['status'] != 'SUMMARY':
                    assert not returned
                row['documents'].append({'document': hit['document'], 'title': hit['title'], 'status': result['status'],
                                         'reason': result['reason'], 'partial': result['partial'], 'latency_ms': result['latency_ms'],
                                         'body_chunks': body['chunk_count'], 'body_chars': body['body_chars'],
                                         'summary': kept, 'dropped': result['meta'].get('dropped', []),
                                         'returned_claims': len(returned)})
            for c in cites.values():
                d = c['document']
                key = tuple(d.values())
                if key not in pdfs:
                    query = urllib.parse.urlencode({'action_item_id': answer['action_item_id'], 'version': d['version'], 'sha256': d['sha256']})
                    request = urllib.request.Request(f"http://127.0.0.1:8156/api/v1/documents/{d['document_id']}/file?{query}", headers=headers)
                    with urllib.request.urlopen(request, timeout=30) as response:
                        assert response.status == 200 and response.headers.get('Content-Type', '').startswith('application/pdf')
                        pdf = response.read()
                    assert hashlib.sha256(pdf).hexdigest() == d['sha256']
                    pdfs[key] = extract_page_texts(pdf)
                pages = pdfs[key]
                assert 1 <= c['page'] <= len(pages)
                assert ' '.join(c['quote'].split()) in ' '.join(pages[c['page']-1].split())
            row['checks'] = ['real Jev EA', '5 complete documents processed', 'frozen simple contract',
                             'real local Qwen', 'no legacy generator', 'only validated sentences',
                             'held/unrelated excluded', 'exact Top5 refs', 'PDF SHA256 and page quote', 'schema valid']
            rows.append(row)
        assert rows
        output.append({'file': str(path), 'case': saved['case'], 'raw_text': saved['raw_text'], 'items': rows,
                       'checks_passed': True})
    assert not args.out.exists(), 'Refusing to overwrite prior verification'
    args.out.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps([{'case': r['case'], 'items': [{k: v for k, v in i.items() if k not in ['documents', 'checks']} for i in r['items']]} for r in output], ensure_ascii=True))


if __name__ == '__main__':
    main()
