"""X6 read-only diagnosis of X4-a (BM25 top100 + dense top100 chunks, document RRF k=60). Gold dev only."""
import json, os, sys, re, statistics as st, collections as C
from pathlib import Path
sys.path[:0]=["ai","backend"]
import numpy as np
from rag_step1.__main__ import load_environment
from rag_step1.embedding import BgeM3, PINNED_REVISION
from rag_step1.gold import load_dev_gold
from rag_step2.retriever import Retriever
from rag_step2.scope import scope_from_gold
from rag_step2.tokenizer import tokenize
from rag_fusion.__main__ import dev_extra_labels
from rag_x4.__main__ import fuse, RRF_K
from rag_x5.__main__ import load_all
load_environment(Path(".env.rag-local"))
xlsx=next(Path("backend/dummy_data").glob("*.xlsx"))
gold=load_dev_gold(xlsx); Q=list(gold.queries); hard=dev_extra_labels(xlsx)
from openpyxl import load_workbook
b=load_workbook(xlsx,read_only=True,data_only=True); it=b["Gold Set"].values; h=next(it); ix={k:i for i,k in enumerate(h)}
route={r[ix["query_id"]]:r[ix["expected_route"]] for r in it if any(r) and r[ix["split"]]=="dev"}; b.close()
emb=BgeM3(PINNED_REVISION,"cpu",cache_folder="storage/hf_cache")
corpus,docs,meta,_,texts=load_all(os.environ["RAG_STRUCTURE_DATABASE_URL"],emb)
qv={q.query:emb.encode([q.query])[0] for q in Q}
D={c.document.doc_key:c.document for c in corpus.chunks}
R={"x4a":Retriever(corpus,lambda s:qv[s])}
for v in ("x5a","x5b"): R[v]=Retriever(corpus,lambda s:qv[s],bm25_texts=texts[v],vectors=np.load(f"storage/rag/x5v2/{v}-vectors.npy"))
N=100
def doc_list(chunks):
    seen,out=[],[]
    for p,_ in chunks:
        k=corpus.chunks[p].document.doc_key
        if k not in seen: seen.append(k); out.append((k,p))
    return out
EN=re.compile(r"[A-Za-z]{3,}")
out={"rows":[], "diversity":{}, "per_query":{}}
for name,r in R.items():
    div=C.defaultdict(list)
    for q in Q:
        sc,_=scope_from_gold(q.metadata_filters); allowed=r.allowed(sc); rel=set(q.relevant_documents); hn=set(hard.get(q.query_id,[]))
        ch={m:r.rank_chunks(q.query,m,sc,N) for m in ("bm25","dense")}
        dl={m:doc_list(ch[m]) for m in ch}
        fused=fuse(dl,["bm25","dense"])
        # full-depth doc ranks (all allowed chunks) for reference
        full={m:[k for k,_ in doc_list(r.rank_chunks(q.query,m,sc,int(allowed.sum())))] for m in ("bm25","dense")}
        rr={}
        for m in dl:
            for rank,(k,_) in enumerate(dl[m],1): rr.setdefault(k,0.0); rr[k]+=1/(RRF_K+rank)
        for m in ("bm25","dense"):
            cnt=C.Counter(corpus.chunks[p].document.doc_key for p,_ in ch[m])
            div[f"{m}_docs"].append(len(cnt)); div[f"{m}_max_chunks_one_doc"].append(max(cnt.values())); div[f"{m}_top3_doc_chunk_share"].append(sum(v for _,v in cnt.most_common(3))/len(ch[m]))
            div[f"{m}_chunks"].append(len(ch[m]))
        sb,sd={k for k,_ in dl["bm25"]},{k for k,_ in dl["dense"]}
        div["overlap_jaccard"].append(len(sb&sd)/len(sb|sd)); div["union_docs"].append(len(sb|sd))
        for d in sorted(rel):
            inb,ind=d in sb,d in sd
            div["rel_total"].append(1); div["rel_in_cand"].append(inb or ind); div["rel_one_list_only"].append((inb or ind) and not (inb and ind))
            div["rel_both"].append(inb and ind); div["rel_top10"].append(d in fused[:10]); div["rel_in_cand_top10"].append((inb or ind) and d in fused[:10])
        if name!="x4a": continue
        out["per_query"][q.query_id]={"top10":fused[:10],"scope":sc.as_dict(),"route":route.get(q.query_id)}
        for d in sorted(rel):
            if d in fused[:10]: continue
            br=next((i+1 for i,(k,_) in enumerate(dl["bm25"]) if k==d),None); dr=next((i+1 for i,(k,_) in enumerate(dl["dense"]) if k==d),None)
            fr=fused.index(d)+1 if d in fused else None
            above=fused[:fr-1] if fr else fused
            tp=D[d].document_type
            bch=[i+1 for i,(p,_) in enumerate(ch["bm25"]) if corpus.chunks[p].document.doc_key==d][:3]
            dch=[i+1 for i,(p,_) in enumerate(ch["dense"]) if corpus.chunks[p].document.doc_key==d][:3]
            q_en=set(w.lower() for w in EN.findall(q.query)); t_en=set(w.lower() for w in EN.findall(D[d].title))
            out["rows"].append({"q":q.query_id,"doc":d,"title":D[d].title,"type":tp,"bm25":br,"dense":dr,"rrf":fr,
                "rrf_score":round(rr.get(d,0),5),"rrf10_score":round(rr[fused[9]],5) if len(fused)>=10 else None,
                "bm25_full":full["bm25"].index(d)+1 if d in full["bm25"] else None,"dense_full":full["dense"].index(d)+1 if d in full["dense"] else None,
                "bm25_chunk_ranks":bch,"dense_chunk_ranks":dch,
                "above_same_type":sum(D[k].document_type==tp for k in above[:10]),"above_sop":sum(D[k].document_type=="SOP" for k in above[:10]),
                "above_hn":sum(k in hn for k in above[:10]),"above_relevant":sum(k in rel for k in above[:10]),
                "scope_allows":sc.allows(D[d]),"route":route.get(q.query_id),
                "title_en_words":sorted(t_en),"query_en_words":sorted(q_en),"ko_en_title_gap":bool(t_en) and not (t_en & q_en),
                "allowed_docs":len({c.document.doc_key for c,a in zip(corpus.chunks,allowed) if a})})
    out["diversity"][name]={k:(round(st.fmean(v),4) if k not in ("rel_total","rel_in_cand","rel_one_list_only","rel_both","rel_top10","rel_in_cand_top10") else int(sum(v))) for k,v in div.items()}
json.dump(out,open(sys.argv[1],"w",encoding="utf-8"),ensure_ascii=False,indent=1)
print(json.dumps(out["diversity"],indent=1))
for x in out["rows"]: print(x["q"],x["doc"],x["type"],x["title"][:24],"| bm25",x["bm25"],"(full",x["bm25_full"],") dense",x["dense"],"(full",x["dense_full"],") rrf",x["rrf"],x["rrf_score"],"vs10th",x["rrf10_score"],"| chunks b",x["bm25_chunk_ranks"],"d",x["dense_chunk_ranks"],"| above same-type",x["above_same_type"],"sop",x["above_sop"],"hn",x["above_hn"],"rel",x["above_relevant"],"| scope",x["scope_allows"],"|",x["route"],"| ko-en gap",x["ko_en_title_gap"])
