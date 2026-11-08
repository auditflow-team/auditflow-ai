import json, sys, statistics as st, re, tiktoken
enc=tiktoken.encoding_for_model("gpt-4o-mini"); print("encoding:",enc.name)
pages=json.load(open(sys.argv[1],encoding="utf-8")); cands=json.load(open(sys.argv[2],encoding="utf-8"))["queries"]
BOIL=re.compile(r"^\s*(AUDITFLOW AI\s+\|\s+SYNTHETIC QUALITY RECORD|(합성 예시 (데이터|문서)\s*[·|]\s*)?SIMULATION / NOT FOR REGULATORY USE\s*\d*)\s*$")
def doc_text(k):  # page-delimited, as an LLM input would be
    return "\n\n".join(f"=== {k} PAGE {p['page']} ===\n{p['text'].rstrip()}" for p in pages[k])
tok={k:len(enc.encode(doc_text(k))) for k in pages}; pg={k:len(v) for k,v in pages.items()}
raw={k:len(enc.encode("".join(p["text"] for p in v))) for k,v in pages.items()}
def dist(xs):
    s=sorted(xs); n=len(s); return {"min":s[0],"mean":round(st.fmean(s),1),"median":st.median(s),"p90":s[min(n-1,int(0.9*n+0.5)-1)],"max":s[-1],"sum":sum(s)}
print("pages per doc", dist(list(pg.values())))
print("tokens per doc (page-delimited)", dist(list(tok.values())), "| raw text only", dist(list(raw.values())))
print("largest docs:", sorted(tok.items(), key=lambda x:-x[1])[:5])
q={qid:sum(tok[d] for d in v["fused"]) for qid,v in cands.items()}
print("per-query sum of ALL candidate doc tokens", dist(list(q.values())))
for K in (10,20,30):
    qk={qid:sum(tok[d] for d in v["fused"][:K]) for qid,v in cands.items()}
    print(f"per-query sum of RRF top-{K} doc tokens", dist(list(qk.values())))
json.dump({"doc_tokens":tok,"doc_pages":pg},open(sys.argv[3],"w"))
