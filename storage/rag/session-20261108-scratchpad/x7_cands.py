import json, os, sys, statistics as st, hashlib, collections as C
from pathlib import Path
sys.path[:0]=["ai","backend"]
from rag_step1.__main__ import load_environment
from rag_step1.embedding import BgeM3, PINNED_REVISION
from rag_step1.gold import load_dev_gold
from rag_step2.corpus import load_corpus
from rag_step2.retriever import Retriever
from rag_step2.scope import scope_from_gold
from rag_x4.__main__ import chunk_doc_list, fuse
from chunker.document import load
from pdf_parser import InMemoryPageStore, PdfPageService
from sqlalchemy import create_engine, text
load_environment(Path(".env.rag-local"))
url=os.environ["RAG_STRUCTURE_DATABASE_URL"]
gold=load_dev_gold(next(Path("backend/dummy_data").glob("*.xlsx")))
emb=BgeM3(PINNED_REVISION,"cpu",cache_folder="storage/hf_cache")
corpus=load_corpus(url,"structure",emb.spec.model_tag)
qv={q.query:emb.encode([q.query])[0] for q in gold.queries}
r=Retriever(corpus,lambda s:qv[s])
out={"queries":{}}
for q in gold.queries:
    sc,_=scope_from_gold(q.metadata_filters)
    ch={m:r.rank_chunks(q.query,m,sc,100) for m in ("bm25","dense")}
    dl={m:chunk_doc_list(r,q.query,m,sc,100) for m in ch}
    fused=fuse(dl,["bm25","dense"])
    rel=set(q.relevant_documents)
    out["queries"][q.query_id]={"bm25_chunks":len(ch["bm25"]),"dense_chunks":len(ch["dense"]),"bm25_docs":len(dl["bm25"]),"dense_docs":len(dl["dense"]),
        "union_docs":len(fused),"allowed_docs":len({c.document.doc_key for c,a in zip(corpus.chunks,r.allowed(sc)) if a}),"fused":fused,
        "recall_at":{str(k):len(rel&set(fused[:k]))/len(rel) for k in (5,10,20,30,40,50,len(fused))}}
# full-text restoration check
e=create_engine(url,connect_args={"options":"-c default_transaction_read_only=on"})
with e.connect() as c:
    docs={r_.doc_key:dict(r_._mapping) for r_ in c.execute(text("select id,doc_key,version,sha256,file_name from documents"))}
    chunks=C.defaultdict(list)
    for k,i,t,ps,pe in c.execute(text("select d.doc_key,c.chunk_index,c.text,c.page_start,c.page_end from document_chunks c join documents d on d.id=c.document_id")): chunks[k].append((i,t,ps,pe))
pages_out={}; rest={"exact":0,"mismatch":[],"index_gap":[]}
for k,d in docs.items():
    svc=PdfPageService(InMemoryPageStore()); p=svc.parse_document(Path("backend/dummy_data")/d["file_name"],d["id"],d["version"])
    assert p.document.sha256==d["sha256"]
    pg=svc.get_document_pages(p.document); src=load(pg)
    cs=sorted(chunks[k]); idx=[x[0] for x in cs]
    if idx!=list(range(len(cs))): rest["index_gap"].append(k)
    if "".join(x[1] for x in cs)==src.text: rest["exact"]+=1
    else: rest["mismatch"].append(k)
    pages_out[k]=[{"page":x.page,"text":x.text} for x in pg]
out["restoration"]=rest
json.dump(out,open(sys.argv[1],"w",encoding="utf-8"),ensure_ascii=False)
json.dump(pages_out,open(sys.argv[2],"w",encoding="utf-8"),ensure_ascii=False)
U=[v["union_docs"] for v in out["queries"].values()]; A=[v["allowed_docs"] for v in out["queries"].values()]
f=lambda xs:{"min":min(xs),"mean":round(st.fmean(xs),1),"median":st.median(xs),"max":max(xs)}
print("bm25 chunks",f([v["bm25_chunks"] for v in out["queries"].values()]),"dense chunks",f([v["dense_chunks"] for v in out["queries"].values()]))
print("bm25 docs",f([v["bm25_docs"] for v in out["queries"].values()]),"dense docs",f([v["dense_docs"] for v in out["queries"].values()]))
print("UNION unique docs",f(U),"| allowed (scope) docs",f(A),"| union/allowed mean %.2f"%st.fmean(u/a for u,a in zip(U,A)))
for k in ("5","10","20","30","40","50"):
    print("macro recall within RRF top",k,round(st.fmean(v["recall_at"][k] for v in out["queries"].values()),4))
print("macro recall within full union", round(st.fmean(v["recall_at"][str(v["union_docs"])] for v in out["queries"].values()),4))
print("restoration:",rest["exact"],"/109 exact; mismatch",rest["mismatch"],"; chunk index gaps",rest["index_gap"])
