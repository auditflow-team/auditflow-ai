import json
H={ # (corpus, mode, depth, scope) -> (R, MRR, nDCG) from ai/rag_step2/README.md
("structure","bm25",50,False):(.5250,.5306,.4693),("structure","dense",50,False):(.5556,.4394,.4284),
("structure","hybrid",50,False):(.5083,.4728,.4381),("structure","hybrid_doc",50,False):(.6111,.5739,.5224),
("fixed","bm25",50,False):(.4806,.4372,.3863),("fixed","dense",50,False):(.4417,.4189,.3839),
("fixed","hybrid",50,False):(.5500,.4633,.4317),("fixed","hybrid_doc",50,False):(.4853,.4972,.4283),
("structure","hybrid",20,False):(.5528,.4850,.4552),("structure","hybrid",100,False):(.5131,.4856,.4452),
("structure","hybrid_doc",20,False):(.5778,.5311,.4929),("structure","hybrid_doc",100,False):(.6111,.5739,.5224),
("fixed","hybrid",20,False):(.5472,.4650,.4345),("fixed","hybrid",100,False):(.5611,.4744,.4395),
("fixed","hybrid_doc",20,False):(.4853,.5050,.4313),("fixed","hybrid_doc",100,False):(.4853,.4972,.4283),
("structure","bm25",50,True):(.5583,.5372,.4829),("structure","dense",50,True):(.5556,.4856,.4590),
("structure","hybrid",50,True):(.4917,.4828,.4429),("structure","hybrid_doc",50,True):(.6278,.5811,.5355),
("fixed","bm25",50,True):(.4806,.4372,.3863),("fixed","dense",50,True):(.4417,.4272,.3905),
("fixed","hybrid",50,True):(.5778,.4756,.4486),("fixed","hybrid_doc",50,True):(.5187,.5039,.4412),
}
seen=set()
for name in ("e1-structure","e1-fixed","e2-structure","e2-fixed"):
    rep=json.load(open(f"storage/rag/step2/{name}.json",encoding="utf-8"))
    corpus=name.split("-")[1]
    for c in rep["conditions"]:
        sc=c["scope"]; sc = sc if isinstance(sc,bool) else str(sc).lower() in ("on","true")
        k=(corpus,c["mode"],c["depth"],sc)
        m=tuple(round(c["metrics"][x],4) for x in ("Recall@5","MRR@5","nDCG@5"))
        h=H.get(k); seen.add(k)
        z=sum(q["metrics"]["Recall@5"]==0 for q in c["queries"]) if "queries" in c and c["queries"] and "metrics" in c["queries"][0] else "?"
        flag="SAME" if h and all(abs(a-b)<5e-5 for a,b in zip(m,h)) else ("DIFF" if h else "n/a")
        print(name, k[1], k[2], "ON" if sc else "OFF", m, h, flag, "R0=",z)
print("historical keys not seen:", set(H)-seen)
print("run:", json.dumps({k:rep["run"][k] for k in ("git_head","embedding_spec_device","dev_queries","gold_split_counts","query_encoding_latency")},ensure_ascii=False))
