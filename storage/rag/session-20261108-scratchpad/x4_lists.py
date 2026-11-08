import json, os, sys
from pathlib import Path
sys.path[:0]=["ai","backend"]
import numpy as np
from sqlalchemy import create_engine, text
from rag_step1.__main__ import load_environment
from rag_step1.embedding import BgeM3, PINNED_REVISION
from rag_step1.gold import load_dev_gold
from rag_step2.corpus import load_corpus
from rag_step2.ranking import Bm25Index
from rag_step2.retriever import Retriever
from rag_step2.scope import scope_from_gold
from rag_step2.tokenizer import tokenize
from rag_x4.__main__ import chunk_doc_list, doc_dense_list, META_FIELDS
load_environment(Path(".env.rag-local"))
gold=load_dev_gold(next(Path("backend/dummy_data").glob("*.xlsx")))
url=os.environ["RAG_STRUCTURE_DATABASE_URL"]
e=create_engine(url,connect_args={"options":"-c default_transaction_read_only=on"})
with e.connect() as c: meta={r.doc_key:dict(r._mapping) for r in c.execute(text("select doc_key,title,document_number,document_type from documents"))}
emb=BgeM3(PINNED_REVISION,"cpu",cache_folder="storage/hf_cache")
qv={q.query:emb.encode([q.query])[0] for q in gold.queries}
corpus=load_corpus(url,"structure",emb.spec.model_tag); ret=Retriever(corpus,lambda s:qv[s])
keys=sorted({c.document.doc_key for c in corpus.chunks}); docs={c.document.doc_key:c.document for c in corpus.chunks}
mi=Bm25Index([tokenize(" ".join(str(meta[k][f]) for f in META_FIELDS if meta[k][f])) for k in keys])
x4=json.load(open("storage/rag/x4/x4-eval.json",encoding="utf-8"))
miss={(r["query"],r["doc"]) for r in x4["rank_rows"] if r["baseline"] is None or r["baseline"]>10}
for q in gold.queries:
    sc,_=scope_from_gold(q.metadata_filters); al=ret.allowed(sc)
    L={"bm25@200":[k for k,_ in chunk_doc_list(ret,q.query,"bm25",sc,200)],"dense@200":[k for k,_ in chunk_doc_list(ret,q.query,"dense",sc,200)],
       "doc_dense":[k for k,_ in doc_dense_list(ret,qv[q.query],al)]}
    s=mi.scores(tokenize(q.query)); L["meta"]=[k for k,v in sorted(zip(keys,s),key=lambda x:-x[1]) if v>0 and sc.allows(docs[k])]
    for d in sorted(q.relevant_documents):
        if (q.query_id,d) in miss:
            rk={n:(l.index(d)+1 if d in l else None) for n,l in L.items()}
            print(q.query_id,d,meta[d]["title"],"|",rk,"| allowed docs",len(L["doc_dense"]),"| base",next(r["baseline"] for r in x4["rank_rows"] if r["query"]==q.query_id and r["doc"]==d))
