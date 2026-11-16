"""Real HTTP audit request -> GPT -> B0 -> Jev -> local simple-1.1.

No browser, dependency overrides, mocks, forced routes or request_text edits.
Results include actual requests/responses and observation-only backend trace.
"""
import argparse
import hashlib
import json
from pathlib import Path
import time
import urllib.error
import urllib.parse
import urllib.request

from app.api.search import SearchAnswerOut
from pdf_parser.extract import extract_page_texts

SESSION = '00000000-0000-4000-8000-000000000001'
AUDITOR = '00000000-0000-4000-8000-0000000000c1'
CASES = {
    'ds': 'CHG-2507 원자재 RM-17 공급처·규격 변경의 변경관리 기록서 가져와',
    'dates': 'CHG-2507 변경 승인일과 현장 적용 가능일은 각각 언제인가요?',
    'stability': 'L-2507 Stability 16주차까지 시점별 함량 결과 값을 알려줘',
    'absent': 'L-2507 Stability 시험의 52주차 함량 결과 값은 얼마인가요?',
}


def norm(s):
    return ' '.join(s.split())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', default='http://127.0.0.1:8156')
    parser.add_argument('--case', choices=CASES, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--trace', type=Path, default=Path('storage/final-integration-20261116/trace.jsonl'))
    args = parser.parse_args()
    assert not args.out.exists(), 'Refusing to reuse existing result'
    report = {'case': args.case, 'raw_text': CASES[args.case], 'calls': [], 'checks': [], 'items': []}

    def save():
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

    def check(name, ok):
        report['checks'].append({'name': name, 'ok': bool(ok)})
        save()
        assert ok, name

    def call(method, path, actor, body=None, raw=False):
        headers = {'Content-Type': 'application/json', 'X-Actor-Id': actor[0], 'X-Actor-Role': actor[1]}
        request = urllib.request.Request(args.base + '/api/v1' + path, method=method, headers=headers,
                                         data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None)
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=900) as response:
                code, payload, content_type = response.status, response.read(), response.headers.get('Content-Type', '')
        except urllib.error.HTTPError as exc:
            code, payload, content_type = exc.code, exc.read(), exc.headers.get('Content-Type', '')
        except Exception as exc:
            report['calls'].append({'method': method, 'path': path, 'error': type(exc).__name__,
                                    'elapsed_ms': round((time.perf_counter()-t0)*1000, 1)})
            save()
            raise
        ms = round((time.perf_counter()-t0)*1000, 1)
        result = payload if raw else json.loads(payload)
        report['calls'].append({'method': method, 'path': path, 'status': code, 'elapsed_ms': ms,
                                'request': body, 'response': {'bytes': len(payload), 'content_type': content_type} if raw else result})
        save()
        print(json.dumps({'case': args.case, 'method': method, 'path': path, 'status': code, 'elapsed_ms': ms}), flush=True)
        return code, result

    start = len(args.trace.read_text(encoding='utf-8').splitlines())
    try:
        code, created = call('POST', '/audit-requests', ('scribe-1', 'SCRIBE'),
                             {'audit_session_id': SESSION, 'auditor_id': AUDITOR, 'raw_text': CASES[args.case]})
        check('real GPT extraction succeeded', code == 201 and created['extraction']['status'] == 'OK')
        check('Action Item v3 prompt', created['extraction']['prompt_version'] == 'action-item-extraction/v3')
        check('extracted nonempty items', bool(created['action_items']))
        report['audit_request_id'] = created['audit_request_id']
        for extracted in created['action_items']:
            check('real LLM item with request_text', extracted['source'] == 'LLM' and bool(extracted['request_text']))
            code, item = call('POST', f"/action-items/{extracted['id']}/confirm", ('scribe-1', 'SCRIBE'),
                              {'unrestricted_scope_fields': [f for f in ['product_code', 'lot_code', 'change_number']
                                                             if extracted[f] is None],
                               'expected_row_version': extracted['row_version']})
            check('confirmed and assigned', code == 200 and item['status'] == 'ASSIGNED')
            actor = (item['assignee_id'], 'ASSIGNEE')
            code, plain = call('POST', '/search', actor,
                              {'audit_session_id': SESSION, 'action_item_id': item['id'],
                               'query_text': item['request_text'], 'top_k': 5})
            check('real B0 Top5', code == 200 and len(plain['hits']) == 5)
            trace_start = len(args.trace.read_text(encoding='utf-8').splitlines())
            code, answer = call('POST', f"/action-items/{item['id']}/auto-search", actor, {'audit_session_id': SESSION})
            check('auto-search HTTP 200', code == 200)
            SearchAnswerOut.model_validate(answer)
            check('request_text preserved', answer['request_text'] == item['request_text'] and answer['query_source'] == 'REQUEST_TEXT')
            check('Top5 unchanged', [{k: v for k, v in h.items() if k != 'section_path'} for h in answer['hits']] == plain['hits'])
            check('real Jev route', answer['route_source'] == 'jev')
            trace = [json.loads(line) for line in args.trace.read_text(encoding='utf-8').splitlines()[trace_start:]]
            routes = [r for r in trace if r['kind'] == 'jev']
            check('real Jev model and no fallback', len(routes) == 1 and routes[0]['model'] == 'jev-1.14.0' and routes[0]['source'] == 'jev')
            check('legacy generator not called', not any(r['kind'] == 'legacy_generator_called' for r in trace))
            summary = {'action_item_id': item['id'], 'display_no': item['display_no'],
                       'request_text': item['request_text'], 'route': answer['route'], 'answer_status': answer['answer_status']}
            report['items'].append(summary)
            if answer['route'] == 'DOCUMENT_SEARCH':
                check('DS has no answer or model call', answer['answer_status'] == 'NOT_REQUESTED' and not answer['claims']
                      and not answer['citations'] and not any(r['kind'] == 'simple_run' for r in trace))
                continue
            runs = [r for r in trace if r['kind'] == 'simple_run']
            docs = [r for r in trace if r['kind'] == 'document_result']
            check('frozen simple Top5 all processed', len(runs) == 1 and runs[0]['contract'] == 'b86ace6574de1d8c'
                  and len(runs[0]['hits']) == len(docs) == len(answer['hits']) == 5)
            check('all Top5 have full stored body', all(h['chunk_count'] > 0 and h['body_chars'] > 0 for h in runs[0]['hits']))
            check('real local Qwen model on all documents', all((d['model'] or '').startswith('qwen3:8b@sha256:') for d in docs))
            check('EA did not become unavailable', answer['answer_status'] in ['ANSWERED', 'NO_EVIDENCE'])
            refs = [h['document'] for h in answer['hits']]
            check('citation metadata and claim links', all(c['document'] in refs and c['page'] >= 1 and c['quote']
                   for c in answer['citations']) and all(c['citation_id'] in {x['citation_id'] for x in answer['citations']}
                                                         for c in answer['claims']))
            files = {}
            for citation in answer['citations']:
                ref = citation['document']
                key = (ref['document_id'], ref['version'], ref['sha256'])
                if key not in files:
                    query = urllib.parse.urlencode({'action_item_id': item['id'], 'version': ref['version'], 'sha256': ref['sha256']})
                    code, pdf = call('GET', f"/documents/{ref['document_id']}/file?{query}", actor, raw=True)
                    check('PDF 200 and exact SHA256', code == 200 and hashlib.sha256(pdf).hexdigest() == ref['sha256'])
                    files[key] = extract_page_texts(pdf)
                check('quote on exact PDF page', 1 <= citation['page'] <= len(files[key]) and
                      norm(citation['quote']) in norm(files[key][citation['page'] - 1]))
            document_checks = []
            for hit, doc in zip(answer['hits'], docs):
                statements = [c['statement'] for c in answer['claims'] if c['citation_id'] in
                              {x['citation_id'] for x in answer['citations'] if x['document'] == hit['document']}]
                kept = [s['text'] for s in doc['sentences']]
                check('only verified sentences returned', all(s in kept for s in statements))
                if doc['status'] != 'SUMMARY':
                    check('unrelated or held document absent from summaries', not statements)
                document_checks.append({'document': hit['document'], 'title': hit['title'], 'status': doc['status'],
                                        'reason': doc['reason'], 'partial': doc['partial'], 'latency_ms': doc['latency_ms'],
                                        'sentences': kept, 'dropped': doc['meta'].get('dropped', [])})
            summary['documents'] = document_checks
            summary['generator'] = [r for r in trace if r['kind'] == 'simple_answer']
        report['complete'] = True
    finally:
        report['trace'] = [json.loads(line) for line in args.trace.read_text(encoding='utf-8').splitlines()[start:]]
        save()


if __name__ == '__main__':
    main()
