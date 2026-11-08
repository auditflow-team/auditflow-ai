import os, sys, re, json, hashlib, subprocess, collections as C
from pathlib import Path
sys.path[:0]=["ai","backend"]
from sqlalchemy import create_engine, text
from openpyxl import load_workbook
from rag_step1.__main__ import load_environment
load_environment(Path(".env.rag-local"))
H=lambda b: hashlib.sha256(b).hexdigest()
pdfs={p.name.split("_",1)[0]:p for p in Path("backend/dummy_data").glob("DOC-*.pdf")}
file_sha={k:H(p.read_bytes()) for k,p in pdfs.items()}
print("PDF files:",len(pdfs),"keys DOC-001..109 complete:", sorted(pdfs)==[f"DOC-{i:03d}" for i in range(1,110)])
# HEAD blob == worktree
def git(*a): return subprocess.run(["git","-c","core.quotepath=false",*a],capture_output=True).stdout
head_mismatch=[k for k,p in pdfs.items() if H(git("show",f"HEAD:{p.as_posix()}"))!=file_sha[k]]
print("worktree != HEAD blob:",head_mismatch)
# pre-hint-removal and pre-DOC-078-fix shas
changed=[l for l in git("show","--name-only","--format=","a538511").decode().splitlines() if l.endswith(".pdf")]
pre={Path(l).name.split("_",1)[0]:H(git("show",f"a538511^:{l}")) for l in changed}
pre78=H(git("show","5cb75f1^:backend/dummy_data/DOC-078_DEV-2507-LOG.pdf"))
print("hint-removal commit changed PDFs:",len(changed))
man=json.load(open("storage/setup/data-hashes.json",encoding="utf-8"))
man_sha={p['file'].split("_",1)[0]:p['sha256'] for p in man['pdfs']}
print("data-hashes.json mismatch:",[k for k in pdfs if man_sha.get(k)!=file_sha[k]])
# xlsx 문서목록 only
wb=load_workbook(next(Path("backend/dummy_data").glob("*.xlsx")),read_only=True,data_only=True)
rows=list(wb["문서목록"].iter_rows(values_only=True)); hi=next(i for i,r in enumerate(rows) if r and "문서ID" in [str(x) for x in r])
hdr=[str(h) for h in rows[hi]]; X={r[0]:dict(zip(hdr,r)) for r in rows[hi+1:] if r and r[0]}; wb.close()
print("xlsx 문서목록 rows:",len(X),"keys == PDF keys:",set(X)==set(pdfs))
st_map={"승인":"APPROVED","합성 예시":"APPROVED","개선 계획":"APPROVED","검토중":"IN_REVIEW","초안":"DRAFT","미승인":"UNAPPROVED"}
nullish=lambda v: None if v in (None,"공통","해당 없음","") else str(v)
for db in ("RAG_STRUCTURE_DATABASE_URL","RAG_FIXED_DATABASE_URL"):
    e=create_engine(os.environ[db],connect_args={"options":"-c default_transaction_read_only=on"})
    with e.connect() as c:
        D={r.doc_key:dict(r._mapping) for r in c.execute(text("select * from documents"))}
        ch=c.execute(text("select d.doc_key,c.document_sha256,c.index_text,c.text,c.created_at,c.embedding_model,c.chunker_version,vector_dims(c.embedding) from document_chunks c join documents d on d.id=c.document_id")).all()
        orphans=c.execute(text("select count(*) from document_chunks c left join documents d on d.id=c.document_id where d.id is null")).scalar()
    e.dispose()
    print(f"===== {db}: documents {len(D)}, chunks {len(ch)}, orphan chunks {orphans}")
    print("  doc_key set == xlsx:", set(D)==set(X), "| docs without chunks:", sorted(set(D)-{r[0] for r in ch}))
    print("  DB documents.sha256 != PDF file:", [k for k in D if D[k]['sha256']!=file_sha[k]])
    print("  chunk.document_sha256 != PDF file:", sorted({r[0] for r in ch if r[1]!=file_sha[r[0]]}))
    print("  DB sha == PRE-hint-removal sha (stale):", [k for k in pre if D[k]['sha256']==pre[k]], "| DOC-078 pre-fix stale:", D['DOC-078']['sha256']==pre78)
    print("  file_name == PDF name:", all(D[k]['file_name']==pdfs[k].name for k in D))
    print("  chunk created_at range:", min(r[4] for r in ch), max(r[4] for r in ch), "| models", {r[5] for r in ch}, "| chunker", {r[6] for r in ch}, "| dims", {r[7] for r in ch})
    mism=C.defaultdict(list)
    for k,d in D.items():
        x=X[k]
        pairs={"문서번호":(x['문서번호'],d['document_number']),"문서명":(x['문서명'],d['title']),"문서유형":(x['문서유형'],d['document_type']),
               "버전":(x['버전'],d['version']),"승인상태":(st_map.get(x['승인상태'],x['승인상태']),d['approval_status']),
               "제품ID":(nullish(x['제품ID']),d['product_code']),"Lot ID":(nullish(x['Lot ID']),d['lot_code']),"변경번호":(nullish(x['변경번호']),d['change_number']),
               "효력 시작일":(str(x['효력 시작일'])[:10] if x['효력 시작일'] else None, str(d['effective_from']) if d['effective_from'] else None)}
        for f,(a,b) in pairs.items():
            if (str(a).strip() if a is not None else None)!=(str(b).strip() if b is not None else None): mism[f].append((k,a,b))
        rm=d['raw_metadata']
        for f in ('문서번호','문서명','문서유형','버전','승인상태'):
            if str(rm.get(f))!=str(x[f]): mism['raw_metadata.'+f].append((k,rm.get(f),x[f]))
    print("  xlsx vs DB field mismatches:", {f:len(v) for f,v in mism.items()} or "none")
    for f,v in mism.items(): print("    ",f,v[:4])
    if db.startswith("RAG_STRUCTURE"):
        pat={"정답 레이블":r"정답\s*레이블","정답 후보":r"정답 후보","오류 유도 후보":r"오류 유도 후보","관련 참고 (PASS)":r"관련 참고\s*\(PASS\)",
             "hard negative":r"(?i)hard\s*negative","핵심 토큰":r"핵심 토큰","기대값":r"기대값","의도된 오류":r"의도된 오류","시나리오 구분":r"시나리오 구분",
             "정답 증빙":r"정답 증빙","유사 문서·다른":r"유사 문서·다른","PASS)":r"\((PASS|FAIL)\)"}
        hits={n:[(r[0]) for r in ch if re.search(p,r[2])] for n,p in pat.items()}
        print("  hint pattern hits in index_text:", {n:len(v) for n,v in hits.items()})
        for n,v in hits.items():
            if v: print("    ",n,sorted(set(v))[:10])
        S=lambda s: re.sub(r"\s+","",s or "")
        byd=C.defaultdict(list)
        for r in ch: byd[r[0]].append(r[2])
        for f,col in (("문서명","title"),("문서번호","document_number"),("문서유형","document_type")):
            cn=sum(S(D[r[0]][col]) in S(r[2]) for r in ch); dn=sum(any(S(D[k][col]) in S(t) for t in byd[k]) for k in D)
            print(f"  xlsx {f} in index_text: chunks {cn}/{len(ch)} ({cn/len(ch):.1%}), docs with >=1 chunk {dn}/{len(D)}")
        nd=[k for k in D if not any(S(D[k]['title']) in S(t) for t in byd[k])]; print("    docs whose 문서명 never appears:",nd)
