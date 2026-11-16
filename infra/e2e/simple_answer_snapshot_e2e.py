"""Read-only replay of userflow Top5/request_text through production EA adapter.

PYTHONPATH=ai python infra/e2e/simple_answer_snapshot_e2e.py --data <userflow-dir>
    --items A-23 A-52 --out storage/simple-replay.json
Uses real local Qwen. Does not rerun GPT, search or Jev; verifies frozen prompts.
"""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
from types import SimpleNamespace
import uuid

from rag_focus_eval.simple import focus_simple as F
from rag_focus_eval.v4.backends_v4 import ExperimentOllamaBackend
from rag_service.document_focus import build_lines, build_sections
from rag_service.evidence import normalize
from rag_service.simple_answer import SimpleAnswerGenerator
from rag_step2.corpus import CorpusChunk, CorpusDocument, DocRef
from rag_step2.scope import Scope


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--items', nargs='+', default=['A-23', 'A-52'])
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise SystemExit('Refusing to overwrite output')
    snapshot = json.loads((args.data / 'userflow_corpus_snapshot_20261116.json').read_text(encoding='utf-8'))
    inputs = json.loads((args.data / 'userflow_input_v1.json').read_text(encoding='utf-8'))['items']
    routes = json.loads((args.data / 'userflow_routes_v1.json').read_text(encoding='utf-8'))['questions']
    routed = {it['action_item_id']: it for q in routes for it in q['items']}
    frozen = {(r['item'], r['doc_key']): r['prompt_sha256'] for r in
              (json.loads(line) for line in (args.data / 'userflow_frozen_prompts_20261116.jsonl').read_text(encoding='utf-8').splitlines())}
    docs, chunks, pages = {}, [], {}
    for d in snapshot['documents']:
        ref = DocRef(uuid.UUID(d['document_id']), d['version'], d['sha256'])
        doc = CorpusDocument(ref, d['doc_key'], d['title'], d['product_code'], d['lot_code'], d['change_number'])
        docs[d['doc_key']] = doc
        chunks.extend(CorpusChunk(doc, c['chunk_index'], c['page_start'], c['page_end'], c['section_path'], c['text'], c['index_text'])
                      for c in d['chunks'])
        pages[ref] = tuple(SimpleNamespace(**p) for p in d['pages'])
    backend = ExperimentOllamaBackend('http://127.0.0.1:11434')
    generator = SimpleAnswerGenerator(backend)
    report = []
    for it in inputs:
        if it['display_no'] not in args.items:
            continue
        route = routed[it['action_item_id']]
        scope = Scope(**route['scope'])
        key = f"{it['candidate_id']}#{it['item_no']}"
        hits = [SimpleNamespace(document=docs[k].ref, title=docs[k].title) for k in it['top5']]
        for k, hit in zip(it['top5'], hits):
            lines = build_lines(build_sections(chunks, hit.document))
            sha = F.prompt_sha256(F.SYSTEM_PROMPT, F.user_message(it['request_text'], hit.title, lines), F.schema())
            assert sha == frozen[key, k], ('frozen prompt mismatch', key, k)
        answer = generator.generate_documents(it['request_text'], chunks, pages.__getitem__, hits,
                                              {h.document.document_id for h in hits}, scope)
        assert answer.status != 'UNAVAILABLE', answer.reason
        for c in answer.citations:
            assert c.document in {h.document for h in hits}
            assert any(p.page == c.page and normalize(c.quote) in normalize(p.text) for p in pages[c.document])
        report.append({'item': key, 'display_no': it['display_no'], 'top5': it['top5'],
                       'frozen_prompts_match': True, 'answer': asdict(answer)})
        print(json.dumps({'item': key, 'status': answer.status, 'claims': len(answer.claims),
                          'latency_ms': answer.latency_ms, **answer.meta}, ensure_ascii=True), flush=True)
    assert len(report) == len(args.items), 'Requested items missing'
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding='utf-8')


if __name__ == '__main__':
    main()
