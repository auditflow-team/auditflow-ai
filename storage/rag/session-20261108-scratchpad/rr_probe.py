import json, os, sys, time, threading, psutil, numpy as np
from huggingface_hub import snapshot_download
REV="953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
t=time.perf_counter()
snapshot_download("BAAI/bge-reranker-v2-m3", revision=REV, cache_dir="storage/hf_cache",
                  allow_patterns=["*.json","*.safetensors","sentencepiece.bpe.model"])
dl=time.perf_counter()-t
sys.path.insert(0,"backend")
from rag_step1.__main__ import load_environment
from sqlalchemy import create_engine, text
load_environment(__import__("pathlib").Path(".env.rag-local"))
eng=create_engine(os.environ["RAG_STRUCTURE_DATABASE_URL"])
with eng.connect() as c:
    texts=[r[0] for r in c.execute(text("SELECT index_text FROM document_chunks ORDER BY id LIMIT 135"))]
eng.dispose()
os.environ["HF_HUB_OFFLINE"]="1"
proc=psutil.Process(); peak=[proc.memory_info().rss]; stop=threading.Event()
def samp():
    while not stop.wait(.05): peak[0]=max(peak[0],proc.memory_info().rss)
th=threading.Thread(target=samp,daemon=True); th.start()
import torch
from sentence_transformers import CrossEncoder
t=time.perf_counter()
m=CrossEncoder("BAAI/bge-reranker-v2-m3", revision=REV, cache_folder="storage/hf_cache", device="cpu", max_length=512)
load=time.perf_counter()-t; rss_load=peak[0]
q="CAPA 시정조치 유효성 확인 결과는 어디에 기록되어 있나요?"
lens=[len(x) for x in m.tokenizer([q]*len(texts), texts)["input_ids"]]
res={}
for n,bs in ((45,16),(45,32),(135,32)):
    ts=[]
    for _ in range(3):
        t=time.perf_counter(); s=m.predict([(q,x) for x in texts[:n]], batch_size=bs, show_progress_bar=False); ts.append(time.perf_counter()-t)
    res[f"{n}pairs_bs{bs}"]=[round(x,2) for x in ts]
s1=m.predict([(q,x) for x in texts[:10]],batch_size=16); s2=m.predict([(q,x) for x in texts[:10]],batch_size=16)
s3=m.predict([(q,x) for x in texts[:10]],batch_size=1)
stop.set(); th.join()
print(json.dumps({"download_s":round(dl,1),"load_s":round(load,2),"rss_after_load_GB":round(rss_load/1e9,2),"peak_rss_GB":round(peak[0]/1e9,2),
 "torch_threads":torch.get_num_threads(),"pair_tokens":{"max":max(lens),"p50":int(np.median(lens)),"over512":sum(l>512 for l in lens)},
 "latency_s":res,"repeat_max_diff":float(np.abs(s1-s2).max()),"bs16_vs_bs1_max_diff":float(np.abs(s1-s3).max()),
 "activation":str(m.activation_fn) if hasattr(m,"activation_fn") else None,"score_sample":[round(float(x),4) for x in s1[:3]]},indent=1))
