import json, os, sys, statistics as st
from pathlib import Path
sys.path[:0]=["ai","backend"]
import numpy as np
from rag_step1.__main__ import load_environment
from rag_step1.embedding import BgeM3, PINNED_REVISION
from rag_step1.gold import load_dev_gold
from rag_step2.retriever import Retriever
from rag_step2.scope import scope_from_gold
from rag_step2.tokenizer import tokenize
from rag_x5.__main__ import load_all
from rag_x4.__main__ import chunk_doc_list
load_environment(Path(".env.rag-local"))
gold=load_dev_gold(next(Path("backend/dummy_data").glob("*.xlsx")))
emb=BgeM3(PINNED_REVISION,"cpu",cache_folder="storage/hf_cache")
corpus,docs,meta,om,texts=load_all(os.environ["RAG_STRUCTURE_DATABASE_URL"],emb)
qv={q.query:emb.encode([q.query])[0] for q in gold.queries}
R={"x4a":Retriever(corpus,lambda s:qv[s])}
for v in ("x5a","x5b"): R[v]=Retriever(corpus,lambda s:qv[s],bm25_texts=texts[v],vectors=np.load(f"storage/rag/x5v2/{v}-vectors.npy"))
hdr_tokens={}
for k,m in meta.items(): hdr_tokens[k]=set(tokenize(" ".join(m.values())))
stats={v:{"bm25_docs":[], "dense_docs":[], "bm25_top10_chunks_same_doc":[]} for v in R}
hdrhit=[]
for q in gold.queries:
    sc,_=scope_from_gold(q.metadata_filters); qt=set(tokenize(q.query))
    hdrhit.append(sum(bool(qt & hdr_tokens[k]) for k in hdr_tokens))
    for v,r in R.items():
        b=r.rank_chunks(q.query,"bm25",sc,100); d=r.rank_chunks(q.query,"dense",sc,100)
        stats[v]["bm25_docs"].append(len({corpus.chunks[p].document.doc_key for p,_ in b}))
        stats[v]["dense_docs"].append(len({corpus.chunks[p].document.doc_key for p,_ in d}))
        top=[corpus.chunks[p].document.doc_key for p,_ in b[:10]]; stats[v]["bm25_top10_chunks_same_doc"].append(10-len(set(top)))
for v,s in stats.items(): print(v,{k:round(st.fmean(x),1) for k,x in s.items()})
print("docs whose header shares >=1 token with query: mean %.1f of 109"%st.fmean(hdrhit))
x=json.load(open("storage/rag/x5v2/x5-eval.json",encoding="utf-8"))
for c,v in x["known_limitation_docs"].items(): print("known",c,[(a["query"],a["doc"],a["rank"],a["is_hard_negative"]) for a in v])
