import json, os, sys, re
from pathlib import Path
sys.path[:0]=["ai","backend"]
from rag_step1.__main__ import load_environment
from rag_step1.embedding import BgeM3, PINNED_REVISION
from rag_step1.gold import load_dev_gold
from rag_step2.corpus import load_corpus
from rag_step2.ranking import dense_search
from rag_step2.retriever import Retriever
from rag_step2.scope import scope_from_gold
from rag_step2.tokenizer import tokenize, IDENTIFIER
from rag_x8b.__main__ import bm25_tokens, split_negations
from rag_x8c.__main__ import dense_query
from rag_x4.__main__ import fuse
from rag_fusion.__main__ import dev_extra_labels
from sqlalchemy import create_engine, text
load_environment(Path(".env.rag-local"))
xlsx=next(Path("backend/dummy_data").glob("*.xlsx"))
gold={q.query_id:q for q in load_dev_gold(xlsx).queries}; hard={k:set(v) for k,v in dev_extra_labels(xlsx).items()}
ov=json.load(open("storage/rag/dev24/gold-overlay.json",encoding="utf-8")); ids=[q for q in sorted(gold) if q not in ov["excluded_queries"]]
rel={q:set(ov["relevant_overrides"].get(q,gold[q].relevant_documents)) for q in ids}; neutral=ov["neutral_documents"]
x10=json.load(open("storage/rag/dev24/x10-dev24-eval.json",encoding="utf-8"))["per_query"]["x8c"]
target=[q for q in ids if x10[q]["recall@5"]<1]
emb=BgeM3(PINNED_REVISION,"cpu",cache_folder="storage/hf_cache")
corpus=load_corpus(os.environ["RAG_STRUCTURE_DATABASE_URL"],"structure",emb.spec.model_tag); r=Retriever(corpus,lambda s:None); C=corpus.chunks
e=create_engine(os.environ["RAG_STRUCTURE_DATABASE_URL"],connect_args={"options":"-c default_transaction_read_only=on"})
with e.connect() as c: M={x[0]:dict(zip(("type","evid","number","title","product","lot","change"),x[1:])) for x in c.execute(text("select doc_key,document_type,evidence_type_code,document_number,title,product_code,lot_code,change_number from documents"))}
doc_tok={}
for ch in C: doc_tok.setdefault(ch.document.doc_key,set()).update(tokenize(ch.index_text))
title_tok={k:set(tokenize(v["title"]+" "+v["number"])) for k,v in M.items()}
out={}
for q in target:
    g=gold[q]; sc,_=scope_from_gold(g.metadata_filters); al=r.allowed(sc); neg=bool(split_negations(g.query))
    qv=emb.encode([g.query])[0]; qvb=emb.encode([dense_query(g.query)[0]])[0] if neg else qv
    btok=bm25_tokens(g.query)[0]
    def dl(ch):
        seen=[];
        for p,_ in ch:
            k=C[p].document.doc_key
            if k not in seen: seen.append(k)
        return seen
    bm=dl(r.bm25.search(btok,100,al)); de=dl(dense_search(r.vectors,qvb,100,al))
    fused=[d for d in fuse({"bm25":[(k,0) for k in bm],"dense":[(k,0) for k in de]},["bm25","dense"]) if d not in neutral.get(q,[])]
    assert fused[:10]==x10[q]["top10"] if "top10" in x10[q] else True
    qt=set(btok)
    def info(d): return {"x8c":fused.index(d)+1 if d in fused else None,"bm25":bm.index(d)+1 if d in bm else None,"dense":de.index(d)+1 if d in de else None,
        **M[d],"q_tokens_in_doc":sorted(qt&doc_tok[d]),"q_tokens_in_title":sorted(qt&title_tok[d]),"label":"REL" if d in rel[q] else ("HN" if d in hard.get(q,set()) else "")}
    out[q]={"query":g.query,"scope":sc.as_dict(),"query_ids":IDENTIFIER.findall(g.query),"bm25_tokens":btok,"negation":neg,
            "missing":{d:info(d) for d in sorted(rel[q]) if (fused.index(d)+1 if d in fused else 999)>5},"top5":[info(d) for d in fused[:5]]}
json.dump(out,open(sys.argv[1],"w",encoding="utf-8"),ensure_ascii=False,indent=1)
for q,v in out.items():
    print("=====",q,v["query"],"| scope",v["scope"],"| ids",v["query_ids"])
    for d,x in v["missing"].items(): print(f"  MISS {d} x8c {x['x8c']} bm25 {x['bm25']} dense {x['dense']} | {x['type']}/{x['evid']} {x['number']} '{x['title']}' P/L/C {x['product']}/{x['lot']}/{x['change']} | q∩title {x['q_tokens_in_title']} | q∩doc {len(x['q_tokens_in_doc'])}/{len(v['bm25_tokens'])}")
    for x in v["top5"]: print(f"   top{x['x8c']} {x['label'] or '-'} bm25 {x['bm25']} dense {x['dense']} | {x['type']} {x['number']} '{x['title']}' P/L/C {x['product']}/{x['lot']}/{x['change']} | q∩title {x['q_tokens_in_title']}")
