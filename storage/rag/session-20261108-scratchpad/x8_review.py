import json, os, sys, re
from pathlib import Path
sys.path[:0]=["ai","backend"]
from rag_step1.__main__ import load_environment
from rag_step1.embedding import BgeM3, PINNED_REVISION
from rag_step1.gold import load_dev_gold
from rag_step2.corpus import load_corpus
from rag_step2.retriever import Retriever
from rag_step2.scope import scope_from_gold
from rag_step2.tokenizer import tokenize
from rag_x4.__main__ import chunk_doc_list, fuse
load_environment(Path(".env.rag-local"))
gold={q.query_id:q for q in load_dev_gold(next(Path("backend/dummy_data").glob("*.xlsx"))).queries}
DOCS={"G011":["DOC-094","DOC-023","DOC-091"],"G021":["DOC-072","DOC-094","DOC-022"],"G023":["DOC-021","DOC-094","DOC-027"],
      "G024":["DOC-023","DOC-021","DOC-100"],"G015":["DOC-021","DOC-023","DOC-037","DOC-036"],"G017":["DOC-037","DOC-036"],"G029":["DOC-036","DOC-042"]}
x4=json.load(open("storage/rag/x4/x4-eval.json",encoding="utf-8"))
emb=BgeM3(PINNED_REVISION,"cpu",cache_folder="storage/hf_cache")
corpus=load_corpus(os.environ["RAG_STRUCTURE_DATABASE_URL"],"structure",emb.spec.model_tag)
qv={gold[q].query:emb.encode([gold[q].query])[0] for q in DOCS}
r=Retriever(corpus,lambda s:qv[s]); C=corpus.chunks; out={}
for q,docs in DOCS.items():
    g=gold[q]; sc,_=scope_from_gold(g.metadata_filters); allowed=int(r.allowed(sc).sum())
    dl={m:chunk_doc_list(r,g.query,m,sc,100) for m in ("bm25","dense")}; fused=fuse(dl,["bm25","dense"])
    assert fused[:10]==x4["per_query"]["x4a100"][q]["top10"], q
    full={m:r.rank_chunks(g.query,m,sc,allowed) for m in ("bm25","dense")}
    def drank(lst,d):
        seen=[]
        for p,_ in lst:
            k=C[p].document.doc_key
            if k not in seen: seen.append(k)
            if k==d: return len(seen)
        return None
    qt=set(tokenize(g.query)); rows=[]
    for d in docs:
        best={m:next(((i+1,p,s) for i,(p,s) in enumerate(full[m]) if C[p].document.doc_key==d),None) for m in full}
        doc_tok=set(t for c in C if c.document.doc_key==d for t in tokenize(c.index_text))
        rows.append({"doc":d,"title":C[next(i for i,c in enumerate(C) if c.document.doc_key==d)].document.title,
            "bm25_doc_n100":drank(full["bm25"][:100],d),"dense_doc_n100":drank(full["dense"][:100],d),
            "bm25_doc_full":drank(full["bm25"],d),"dense_doc_full":drank(full["dense"],d),
            "rrf_rank":fused.index(d)+1 if d in fused else None,"in_union":d in fused,
            "best_chunk":{m:({"chunk_rank":b[0],"chunk":f"{C[b[1]].document.doc_key}#{C[b[1]].chunk_index}","pages":f"{C[b[1]].page_start}-{C[b[1]].page_end}",
                               "section":C[b[1]].section_path,"text":re.sub(r'\s+',' ',C[b[1]].text)[:260]} if b else None) for m,b in best.items()},
            "query_tokens_in_doc":sorted(qt&doc_tok),"query_tokens_missing":sorted(qt-doc_tok)})
    t1=fused[0]; t1tok=set(t for c in C if c.document.doc_key==t1 for t in tokenize(c.index_text))
    out[q]={"query":g.query,"scope":sc.as_dict(),"union":len(fused),"top1":t1,"top1_tokens_missing":sorted(qt-t1tok),"query_tokens":sorted(qt),"rows":rows}
json.dump(out,open(sys.argv[1],"w",encoding="utf-8"),ensure_ascii=False,indent=1)
for q,v in out.items():
    print("=====",q,v["query"],"| union",v["union"],"| top1",v["top1"],"missing in top1:",v["top1_tokens_missing"])
    for x in v["rows"]:
        print(f"  {x['doc']} {x['title'][:28]} | BM25 n100 {x['bm25_doc_n100']} full {x['bm25_doc_full']} | Dense n100 {x['dense_doc_n100']} full {x['dense_doc_full']} | RRF {x['rrf_rank']} | union {x['in_union']}")
        print(f"     query tokens missing in doc: {x['query_tokens_missing']}")
        for m in ("bm25","dense"):
            b=x["best_chunk"][m]
            if b: print(f"     best {m} chunk: rank {b['chunk_rank']} {b['chunk']} p{b['pages']} [{b['section']}] «{b['text'][:170]}»")
