import os, json, sys
from pathlib import Path
sys.path.insert(0,"backend")
from rag_step1.__main__ import load_environment
from sqlalchemy import create_engine, text
load_environment(Path(".env.rag-local"))
eng=create_engine(os.environ["RAG_STRUCTURE_DATABASE_URL"], connect_args={"options":"-c default_transaction_read_only=on"})
with eng.connect() as c:
    q=lambda s,**k: c.execute(text(s),k).all()
    tabs=[r[0] for r in q("select table_name from information_schema.tables where table_schema='public' order by 1")]
    print("tables:",tabs)
    for t in ("documents","document_chunks","document_pages"):
        print("==",t)
        for r in q("select column_name,data_type,is_nullable from information_schema.columns where table_schema='public' and table_name=:t order by ordinal_position",t=t): print("  ",r)
    n=q("select count(*) from documents")[0][0]; print("documents",n)
    cols=[r[0] for r in q("select column_name from information_schema.columns where table_schema='public' and table_name='documents'")]
    for col in cols:
        if col in ("raw_metadata",): continue
        nn=q(f'select count(*) from documents where "{col}" is not null')[0][0]
        dv=q(f'select count(distinct "{col}"::text) from documents')[0][0]
        ex=[r[0] for r in q(f'select distinct "{col}"::text from documents where "{col}" is not null order by 1 limit 12')]
        print(f"  {col}: non-null {nn}/{n}, distinct {dv}, ex {ex if dv<=40 else ex[:5]}")
    if "raw_metadata" in cols:
        keys=q("select k, count(*) from documents, jsonb_object_keys(raw_metadata::jsonb) k group by k order by 2 desc, 1")
        print("raw_metadata keys:",keys)
