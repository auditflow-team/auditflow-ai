import os, sys, re, json, collections as C
from pathlib import Path
sys.path[:0]=["ai","backend"]
from sqlalchemy import create_engine, text
from rag_step1.__main__ import load_environment
load_environment(Path(".env.rag-local"))
e=create_engine(os.environ["RAG_STRUCTURE_DATABASE_URL"],connect_args={"options":"-c default_transaction_read_only=on"})
with e.connect() as c:
    q=lambda s: c.execute(text(s)).all()
    print("FK orphan chunks:", q("select count(*) from document_chunks c left join documents d on d.id=c.document_id where d.id is null")[0][0])
    print("chunk sha != doc sha:", q("select count(*) from document_chunks c join documents d on d.id=c.document_id where c.document_sha256<>d.sha256")[0][0])
    print("chunks with NULL section_path:", q("select count(*), sum(case when chunk_index=0 then 1 else 0 end) from document_chunks where section_path is null")[0])
    print("NULL meta in docs (number,title,type,evid):", q("select sum((document_number is null)::int),sum((title is null)::int),sum((document_type is null)::int),sum((evidence_type_code is null)::int) from documents")[0])
    rows=q("select d.doc_key,d.document_number,d.title,d.document_type,d.evidence_type_code,c.chunk_index,c.section_path,c.index_text,c.text from document_chunks c join documents d on d.id=c.document_id")
n=len(rows); ns=lambda s: re.sub(r"\s+","",s or "")
cnt=C.Counter()
for k,num,title,typ,ev,i,sec,it,tx in rows:
    cnt['doc_key']+= k in it; cnt['number']+= ns(num) in ns(it); cnt['title']+= ns(title) in ns(it)
    cnt['type']+= re.search(r"(?<![A-Za-z가-힣])"+re.escape(typ)+r"(?![A-Za-z])", it) is not None
    cnt['evidence_code']+= ev in it
    if sec:
        last=sec.split(">")[-1].strip(); cnt['section_last_in_text']+= ns(last) in ns(it); cnt['sec_total']+=1
    cnt['index_eq_text']+= it==tx
print({k:f"{v}/{n if k!='section_last_in_text' else cnt['sec_total']}" for k,v in cnt.items() if k!='sec_total'})
ev=json.load(open('storage/rag/x4/x4-eval.json',encoding='utf-8'))
s=ev['summary']['baseline']; print("baseline candidate recall macro",s['candidate_recall'],"micro",s['relevant_in_candidates'],"/68 =",round(s['relevant_in_candidates']/68,4))
