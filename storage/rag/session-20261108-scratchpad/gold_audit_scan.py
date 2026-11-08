"""Dev24 Gold audit: answer-signature scan over ALL 109 parsed PDFs (no search ranks used). Read-only."""
import json, os, re, sys
from pathlib import Path
sys.path[:0] = ["ai", "backend"]
from rag_step1.__main__ import load_environment
from rag_step1.gold import load_dev_gold
from rag_fusion.__main__ import dev_extra_labels
from sqlalchemy import create_engine, text

S = Path(sys.argv[1])
P = json.load(open(S / "x7-pages.json", encoding="utf-8"))
load_environment(Path(".env.rag-local"))
e = create_engine(os.environ["RAG_STRUCTURE_DATABASE_URL"], connect_args={"options": "-c default_transaction_read_only=on"})
with e.connect() as c:
    M = {r[0]: dict(zip(("number", "title", "type", "version", "status", "product", "lot", "change", "file"), r[1:]))
         for r in c.execute(text("select doc_key,document_number,title,document_type,version,approval_status,product_code,lot_code,change_number,file_name from documents"))}
xlsx = next(Path("backend/dummy_data").glob("*.xlsx"))
gold = {q.query_id: q for q in load_dev_gold(xlsx).queries}
hard = {k: set(v) for k, v in dev_extra_labels(xlsx).items()}
ov = json.load(open("storage/rag/dev24/gold-overlay.json", encoding="utf-8"))
ids = [q for q in sorted(gold) if q not in ov["excluded_queries"]]
rel = {q: set(ov["relevant_overrides"].get(q, gold[q].relevant_documents)) for q in ids}
neutral = ov["neutral_documents"]
# answer signatures defined from the QUESTION wording only: (all-of patterns, any-of patterns)
SIG = {
 "G001": (["SUP-01", "SUP-02", r"v1\.4", r"v2\.0"], []),
 "G002": (["2025-07-18", "2025-08-04"], [r"적용 ?가능"]),
 "G003": ([r"98\.0", r"102\.0"], ["시료"]),
 "G004": ([r"99\.2", r"100\.1", r"99\.6"], []),
 "G005": (["함량"], [r"8\s?주", r"T8|8W"]),
 "G007": ([], [r"안정성.{0,40}결론|결론.{0,40}안정성|Stability.{0,40}결론|결론.{0,40}Stability"]),
 "G008": (["DEV-2507-03"], [r"최초 ?발견|발견했|발견하"]),
 "G009": (["라벨"], [r"전사 과정|한 자리 문자|원인 판정|원인은|원인으로"]),
 "G010": (["RM-17", "L-2507"], [r"칭량|불출|제조 투입|투입 기록"]),
 "G011": ([], [r"CoA의 적합|CoA 적합|공급자 시험 결과의 적합|CoA가 적합"]),
 "G012": (["CAPA"], [r"효과성 기준|효과성은|효과성 확인은|효과성 판정"]),
 "G013": (["CAPA-2507-01", "DEV-2507-03-CAPA"], []),
 "G014": (["영향"], [r"제품 품질:|평가 요약 제품 품질|검토 대상"]),
 "G015": ([], [r"2025-07-20.{0,200}2025-08-01|2025-07-18.{0,300}2025-08-04"]),
 "G016": (["RM-17-COA-2507"], []),
 "G021": ([r"CoA|성적서"], [r"외부 ?원?라벨|라벨.{0,25}대조|대조.{0,25}라벨"]),
 "G022": ([], [r"(보류|격리).{0,120}(외부 라벨|내부 식별|내부 자재|내부 라벨)|(외부 라벨|내부 식별|내부 자재|내부 라벨).{0,120}(보류|격리)"]),
 "G023": ([], [r"RM17-SPEC v2\.0|RM17-SPEC v1\.4"]),
 "G024": ([], [r"다른 제품.{0,12}Lot|포괄 승인|자동 확대"]),
 "G025": ([], [r"평균.{0,15}(상쇄|가리|통과)|평균값으로"]),
 "G027": ([], [r"동일시하지 않|CAPA 문서와|CAPA.{0,25}(별도|분리)|(별도|분리).{0,25}CAPA"]),
 "G028": (["효과성"], [r"3개.{0,25}Lot|세 Lot|연속 3개|후속 3개|세 입고"]),
 "G029": (["함량"], [r"99\.2|반복값"]),
 "G030": (["LT-2507-T04"], []),
}
norm = lambda t: re.sub(r"\s+", " ", t)
out = {}
for q in ids:
    alls, anys = SIG[q]
    hits = []
    for d, pages in P.items():
        full = " ".join(norm(p["text"]) for p in pages)
        if not all(re.search(a, full) for a in alls):
            continue
        if anys and not any(re.search(a, full) for a in anys):
            continue
        snips = []
        for p in pages:
            t = norm(p["text"])
            for a in (anys or alls):
                for m in re.finditer(a, t):
                    s = f"p{p['page']}: …{t[max(0, m.start()-90):m.end()+130]}…"
                    if not any(s[5:70] == x[5:70] for x in snips):
                        snips.append(s)
                    break
        lab = "GOLD" if d in rel[q] else ("HN" if d in hard.get(q, set()) else ("NEUTRAL" if d in neutral.get(q, []) else ""))
        hits.append({"doc": d, "label": lab, **{k: M[d][k] for k in ("number", "title", "type", "version", "status", "product", "lot", "change")},
                     "snippets": snips[:3]})
    gold_not_hit = sorted(rel[q] - {h["doc"] for h in hits})
    out[q] = {"query": gold[q].query, "filters": gold[q].metadata_filters, "gold": sorted(rel[q]), "hard_negatives": sorted(hard.get(q, set())),
              "signature": {"all": alls, "any": anys}, "hits": hits, "gold_without_signature_hit": gold_not_hit}
json.dump(out, open(S / "gold-audit-scan.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
for q, v in out.items():
    print(f"{q}: hits {len(v['hits'])} | gold {v['gold']} | gold w/o hit {v['gold_without_signature_hit']} | non-gold hits {[ (h['doc'],h['label']) for h in v['hits'] if h['label']!='GOLD']}")
