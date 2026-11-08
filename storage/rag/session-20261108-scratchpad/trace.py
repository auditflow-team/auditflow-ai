import json, os, sys, hashlib
import numpy as np
sys.path.insert(0,"backend")
from rag_step1.__main__ import load_environment
from rag_step1.embedding import BgeM3, PINNED_REVISION
from rag_step1.gold import load_dev_gold
from rag_step2.corpus import load_corpus
from rag_step2.ranking import dense_search
from rag_step2.scope import UNRESTRICTED
from rag_step2.retriever import Retriever
load_environment(__import__("pathlib").Path(".env.rag-local"))
# Recall@5==0 counts at N=50 Scope OFF, compare README (Structure 10/9/10/6, Fixed 10/12/8/9)
for e in ("structure","fixed"):
    r=json.load(open(f"storage/rag/step2/e1-{e}.json",encoding="utf-8"))
    print(e,"R0", {c["mode"]:sum(q["recall@5"]==0 for q in c["queries"]) for c in r["conditions"] if c["depth"]==50})
gold=load_dev_gold(__import__("pathlib").Path(sys.argv[1]))
m=BgeM3(PINNED_REVISION,"cpu",cache_folder="storage/hf_cache")
corpus=load_corpus(os.environ["RAG_STRUCTURE_DATABASE_URL"],"structure",m.spec.model_tag)
ret=Retriever(corpus, lambda q: None)
dup={}
for i,c in enumerate(corpus.chunks): dup.setdefault(hashlib.sha256(c.index_text.encode()).hexdigest(),[]).append(i)
dupset={i for v in dup.values() if len({corpus.chunks[j].document.doc_key for j in v})>1 for i in v}
print("chunks with identical index_text in another doc:", len(dupset))
allowed=np.ones(len(corpus.chunks),bool)
for q in gold.queries:
    qv=m.encode([q.query])[0]
    ranking=dense_search(corpus.vectors,qv,50,allowed)
    docs=[];best={}
    for pos,s in ranking:
        k=corpus.chunks[pos].document.doc_key
        if k not in best: best[k]=(s,pos); docs.append(k)
    rel=set(getattr(q,"relevant_documents",[]))
    rel={getattr(x,"doc_key",x) for x in rel}
    gap=best[docs[4]][0]-best[docs[5]][0] if len(docs)>5 else None
    near=[d for d in docs[3:8] if d in rel]
    if gap is not None and (gap<1e-4 or near):
        print(q.query_id, "rel", sorted(rel), "ranks4-8:", [(i+4,d,round(float(best[d][0]),7),"DUP" if best[d][1] in dupset else "") for i,d in enumerate(docs[3:8])], "gap5-6=%.2e"%gap)
