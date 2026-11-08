import json, os, sys, re, hashlib, collections as C
from pathlib import Path
sys.path.insert(0,"backend"); sys.path.insert(0,"ai")
from rag_step1.__main__ import load_environment
from sqlalchemy import create_engine, text
from rag_step2.tokenizer import IDENTIFIER
load_environment(Path(".env.rag-local"))
gold={g['query_id']:g for g in json.load(open(sys.argv[1],encoding='utf-8'))}
cand={e['query_id']:e for e in json.load(open('storage/rag/rerank/candidates.json',encoding='utf-8'))['queries']}
fus=json.load(open('storage/rag/fusion/fusion-structure.json',encoding='utf-8'))['baseline_trace']
eng=create_engine(os.environ["RAG_STRUCTURE_DATABASE_URL"], connect_args={"options":"-c default_transaction_read_only=on"})
with eng.connect() as c:
    D={r.doc_key:dict(r._mapping) for r in c.execute(text("select doc_key,document_number,version,title,document_type,evidence_type_code,approval_status,product_code,lot_code,change_number from documents"))}
    CH=c.execute(text("select d.doc_key,c.chunk_index,c.index_text from document_chunks c join documents d on d.id=c.document_id")).all()
txt=C.defaultdict(list); h2d=C.defaultdict(set)
for k,i,t in CH:
    txt[k].append(t); h2d[hashlib.sha256(t.encode()).hexdigest()].add(k)
def dupfrac(k):
    ts=txt[k]; return sum(len(h2d[hashlib.sha256(t.encode()).hexdigest()])>1 for t in ts), len(ts)
def m(k):
    d=D[k]; return f"{k}[{d['document_type']}/{d['evidence_type_code']}|{d['document_number']}|{d['title']}|{d['product_code']}/{d['lot_code']}/{d['change_number']}|{d['version']}|{d['approval_status']}]"
out=[]
for q,t in fus.items():
    if not t['missed']: continue
    g=gold[q]; e=cand[q]; order=[x['doc_key'] for x in e['rrf_order']]; rs={x['doc_key']:x['rrf_score'] for x in e['rrf_order']}
    print("=================",q,g['query_type'],g['expected_route'],"|",g['query'])
    print("  filters",g['metadata_filters'],"scope",e['scope'],"HN",g['hard_negative_doc_ids'])
    print("  ids in query:",IDENTIFIER.findall(g['query']))
    print("  TOP5:"); [print("    ",i+1,m(x),"HN" if x in str(g['hard_negative_doc_ids']) else "", "rrf=%.5f"%rs[x]) for i,x in enumerate(order[:5])]
    print("  rank5 rrf=%.5f"%rs[order[4]])
    for mm in t['missed']:
        k=mm['doc']; br=order.index(k)+1 if k in order else None
        df=dupfrac(k)
        print("  MISS",m(k),"| base",br,"bm25",mm['list_ranks']['bm25'],"dense",mm['list_ranks']['dense'],"rrf",("%.5f"%rs[k]) if k in rs else None,"| ctxloss",mm['best_chunk_lacks_title_and_docnumber'],"| dupchunks %d/%d"%df, "| qid_absent",mm['query_identifiers_absent_from_doc'])
