import os, json, sys, re, collections as C
from pathlib import Path
sys.path.insert(0,"backend")
from rag_step1.__main__ import load_environment
from sqlalchemy import create_engine, text
from openpyxl import load_workbook
load_environment(Path(".env.rag-local"))
xlsx=next(Path("backend/dummy_data").glob("*.xlsx"))
wb=load_workbook(xlsx, read_only=True, data_only=True)
#print("sheets:",wb.sheetnames)
for ws in []:
    rows=ws.iter_rows(values_only=True); hdr=next(rows)
    print(" ",ws.title,"cols:",[h for h in hdr if h])
wb.close()
eng=create_engine(os.environ["RAG_STRUCTURE_DATABASE_URL"], connect_args={"options":"-c default_transaction_read_only=on"})
with eng.connect() as c:
    docs=[dict(r._mapping) for r in c.execute(text("select doc_key,document_number,version,title,document_type,approval_status,effective_from,product_code,lot_code,change_number,owner_department,disclosure_class,evidence_type_code,file_name,raw_metadata from documents order by doc_key"))]
    chunks=c.execute(text("select d.doc_key,c.chunk_index,c.index_text from document_chunks c join documents d on d.id=c.document_id")).all()
print("dup document_number:", [k for k,v in C.Counter(d['document_number'] for d in docs).items() if v>1], "dup title:", [k for k,v in C.Counter(d['title'] for d in docs).items() if v>1])
for k in ('document_number','title'):
    dn=[k2 for k2,v in C.Counter(d[k] for d in docs).items() if v>1]
    print(k, [(d['doc_key'],d[k],d['version'],d['approval_status']) for d in docs if d[k] in dn])
print("type x status:", C.Counter((d['document_type'],d['approval_status']) for d in docs))
print("type x evidence:", C.Counter((d['document_type'],d['evidence_type_code']) for d in docs))
print("product/lot/change null by type:", C.Counter((d['document_type'], d['product_code'] is None, d['lot_code'] is None) for d in docs))
print("raw_metadata sample:", json.dumps(docs[20]['raw_metadata'],ensure_ascii=False, default=str))
# PDF agreement
from pdf_parser import InMemoryPageStore, PdfPageService
import uuid
agree=C.Counter(); miss=C.defaultdict(list)
def norm(s): return re.sub(r"\s+","",s or "")
for d in docs:
    svc=PdfPageService(InMemoryPageStore()); p=Path("backend/dummy_data")/d['file_name']
    parsed=svc.parse_document(p, uuid.uuid4(), d['version']); pages=svc.get_document_pages(parsed.document)
    full=norm(" ".join(pg.text for pg in pages))
    checks={"document_number":d['document_number'],"title":d['title'],"version":d['version'],"product_code":d['product_code'],"lot_code":d['lot_code'],"change_number":d['change_number'],"effective_from":str(d['effective_from']) if d['effective_from'] else None,"doc_key":d['doc_key']}
    for k,v in checks.items():
        if v is None: agree[(k,'null')]+=1; continue
        ok=norm(v) in full; agree[(k,ok)]+=1
        if not ok: miss[k].append(d['doc_key'])
print("PDF contains DB value:", sorted(((k,str(v)),n) for (k,v),n in agree.items()))
for k,v in miss.items(): print("  not in PDF",k,len(v),v[:15])
# presence in index_text
byd=C.defaultdict(list)
for k,i,t in chunks: byd[k].append((i,t))
pres=C.Counter()
for d in docs:
    ch=byd[d['doc_key']]
    for f in ('document_number','title','product_code','lot_code','change_number','document_type'):
        v=d[f]
        if v: pres[(f,'chunks_with_value')]+=sum(norm(v) in norm(t) for _,t in ch); pres[(f,'chunks_total')]+=len(ch)
print("index_text presence:", {f:f"{pres[(f,'chunks_with_value')]}/{pres[(f,'chunks_total')]}" for f in ('document_number','title','product_code','lot_code','change_number','document_type')})
