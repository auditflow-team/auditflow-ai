import json, os, sys, re, collections as C
from pathlib import Path
sys.path.insert(0,"backend"); sys.path.insert(0,"ai")
from rag_step1.__main__ import load_environment
from sqlalchemy import create_engine, text
from rag_step2.tokenizer import tokenize
load_environment(Path(".env.rag-local"))
gold=json.load(open(sys.argv[1],encoding='utf-8'))
eng=create_engine(os.environ["RAG_STRUCTURE_DATABASE_URL"], connect_args={"options":"-c default_transaction_read_only=on"})
with eng.connect() as c:
    D={r.doc_key:dict(r._mapping) for r in c.execute(text("select doc_key,document_type,evidence_type_code,product_code,lot_code,change_number,title from documents"))}
    CH=c.execute(text("select d.doc_key,c.index_text from document_chunks c join documents d on d.id=c.document_id")).all()
print("filter keys:", C.Counter(k for g in gold for k in json.loads(g['metadata_filters'] or '{}')))
print("document_role values:", [(g['query_id'],json.loads(g['metadata_filters'] or '{}').get('document_role')) for g in gold if 'document_role' in (g['metadata_filters'] or '')])
print("scenario triple share:", C.Counter((d['product_code'],d['lot_code'],d['change_number']) for d in D.values()).most_common(6))
rel=lambda g:[p.strip() for p in str(g['relevant_doc_ids']).split('|') if p.strip()]
print("relevant doc types per query:")
for g in gold: print("  ",g['query_id'], sorted(C.Counter(D[k]['document_type'] for k in rel(g)).items()), "|", g['query'])
full=C.defaultdict(str)
for k,t in CH: full[k]+=" "+t.lower()
terms=["검증","validation","계획","protocol","결과","report","성적서","coa","안정성","stability","승인","승인 기록","라벨","제조기록","mbr","함량","8월","2025-08"]
for k in ["DOC-036","DOC-037","DOC-056","DOC-057","DOC-058","DOC-091","DOC-094","DOC-023","DOC-021"]:
    print(k, D[k]['title'], {t:full[k].count(t) for t in terms if full[k].count(t)})
df={t:sum(t in v for v in full.values()) for t in terms}; print("docs containing term:", df)
