import json, sys, collections as C
from pathlib import Path
from openpyxl import load_workbook
xlsx=next(Path("backend/dummy_data").glob("*.xlsx"))
wb=load_workbook(xlsx, read_only=True, data_only=True)
print("== 메타데이터정의")
for r in wb["메타데이터정의"].iter_rows(values_only=True):
    if any(r): print("  ", [x for x in r if x is not None])
ws=wb["Gold Set"]; rows=ws.iter_rows(values_only=True); hdr=next(rows); ix={h:i for i,h in enumerate(hdr)}
dev=[]; split=C.Counter()
for r in rows:
    if not any(r): continue
    split[r[ix['split']]]+=1
    if r[ix['split']]!='dev': continue   # holdout/test rows: only split read
    dev.append({h:r[i] for h,i in ix.items()})
print("split counts", split)
rel=lambda x: [p.strip() for p in str(x['relevant_doc_ids'] or '').split('|') if p.strip()]
hn=lambda x: [p.strip() for p in str(x['hard_negative_doc_ids'] or '').split('|') if p.strip()]
print("relevant count dist", sorted(C.Counter(len(rel(x)) for x in dev).items()))
print(">5:", [(x['query_id'],len(rel(x))) for x in dev if len(rel(x))>5])
print("hard negative count dist", sorted(C.Counter(len(hn(x)) for x in dev).items()))
print("expected_route", C.Counter(x['expected_route'] for x in dev))
print("query_type", C.Counter(x['query_type'] for x in dev))
json.dump(dev, open(sys.argv[1],"w",encoding="utf-8"), ensure_ascii=False, indent=1, default=str)
wb.close()
