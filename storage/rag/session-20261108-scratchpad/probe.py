import json, time, numpy as np, torch
from rag_step1.embedding import BgeM3, PINNED_REVISION
t=time.perf_counter()
m = BgeM3(PINNED_REVISION, "cpu", cache_folder="storage/hf_cache")
load=time.perf_counter()-t
texts=["문서 임베딩 출력 차원 확인","CAPA-2024-017 시정조치 보고서","Lot L-0042 멸균 밸리데이션 결과"]
v=m.encode(texts); v2=m.encode(texts)
print(json.dumps({"load_s":round(load,2),"shape":v.shape,"dtype":str(v.dtype),
 "norms":np.linalg.norm(v,axis=1).round(7).tolist(),"repeat_max_abs_diff":float(np.abs(v-v2).max()),
 "spec":m.spec.__dict__,"tag":m.spec.model_tag,"threads":torch.get_num_threads(),
 "max_seq":m.model.max_seq_length}, default=str, indent=1))
