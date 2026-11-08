import json, os, sys, hashlib, numpy as np
from pathlib import Path
from sqlalchemy import create_engine, text
for l in Path(".env.rag-local").read_text(encoding="utf-8-sig").splitlines():
    if "=" in l and not l.startswith("#"): k,v=l.split("=",1); os.environ[k.strip()]=v.strip()
manifest=json.loads(Path("storage/setup/data-hashes.json").read_text(encoding="utf-8"))
print("manifest keys:", list(manifest)[:5] if isinstance(manifest,dict) else type(manifest))
local={p.name.split("_",1)[0]: hashlib.sha256(p.read_bytes()).hexdigest() for p in Path("backend/dummy_data").glob("DOC-*.pdf")}
out={}
for e in ("structure","fixed"):
    eng=create_engine(os.environ[f"RAG_{e.upper()}_DATABASE_URL"])
    with eng.connect() as c:
        q=lambda s: c.execute(text(s)).all()
        docs=q("SELECT doc_key, sha256 FROM documents")
        r={"documents":len(docs),
           "pdf_hash_mismatch":sum(local.get(k)!=h for k,h in docs),
           "chunks":q("SELECT count(*) FROM document_chunks")[0][0],
           "docs_with_chunks":q("SELECT count(DISTINCT document_id) FROM document_chunks")[0][0],
           "chunker_versions":[x[0] for x in q("SELECT DISTINCT chunker_version FROM document_chunks")],
           "models":[x[0] for x in q("SELECT DISTINCT embedding_model FROM document_chunks")],
           "dims":[x[0] for x in q("SELECT DISTINCT vector_dims(embedding) FROM document_chunks")],
           "chunk_sha_mismatch":q("SELECT count(*) FROM document_chunks c JOIN documents d ON d.id=c.document_id WHERE c.document_sha256<>d.sha256")[0][0],
        }
        try: r["pages"]=q("SELECT count(*) FROM document_pages")[0][0]
        except Exception as ex: r["pages"]=f"n/a {type(ex).__name__}"
        norms=np.array([x[0] for x in q("SELECT vector_norm(embedding) FROM document_chunks")])
        r["norm_min_max"]=[float(norms.min()), float(norms.max())]
        out[e]=r
    eng.dispose()
print(json.dumps(out,indent=1,ensure_ascii=False))
