"""Build the RAG failure analysis package from EXISTING records only (no retrieval, no API, read-only DB)."""
import csv, hashlib, json, os, re, shutil, sys, zipfile
from pathlib import Path
from openpyxl import load_workbook
sys.path[:0] = ["ai", "backend"]
from rag_step1.__main__ import load_environment
from sqlalchemy import create_engine, text

S = Path(sys.argv[1])
OUTDIR = Path("storage/rag/analysis/rag-failure-pack")
ZIP = Path("storage/rag/analysis/rag-failure-analysis-5q.zip")
QIDS = ["G013", "G023", "G025", "G020", "G026"]
WHY = {"G025": "관련 문서 누락 가능성 (Gold에 없는 절차서가 질문에 직접 답하는 문장을 포함하는지)",
       "G023": "질문 식별자(RM17-SPEC)와 Gold 정답(DOC-094 CoA)의 불일치 가능성",
       "G013": "두 문서를 비교해야 답할 수 있는 질문 (문서 하나씩으로는 판단이 어려움)",
       "G020": "후보 내부 누락이 가장 많은 실패 사례 (7건). 범위 없는 모호한 질문, SOP가 상위 점유",
       "G026": "후보 내부 누락 2건. 같은 유형 형제 문서 경쟁 + 한쪽 검색기에서만 높은 순위"}


def H(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def sp(v):
    return [p.strip() for p in str(v or "").split("|") if p.strip()]


if OUTDIR.exists():
    shutil.rmtree(OUTDIR)
(OUTDIR / "pdfs").mkdir(parents=True)
xlsx = next(Path("backend/dummy_data").glob("*.xlsx"))
wb = load_workbook(xlsx, read_only=True, data_only=True)
it = wb["Gold Set"].values
hd = next(it)
ix = {k: i for i, k in enumerate(hd)}
gold = {}
for r in it:
    if not any(r) or r[ix["split"]] != "dev":
        continue  # holdout rows: only `split` is read
    if r[ix["query_id"]] in QIDS:
        gold[r[ix["query_id"]]] = {"query": r[ix["query"]], "query_type": r[ix["query_type"]],
                                   "relevant": sp(r[ix["relevant_doc_ids"]]), "hard_negatives": sp(r[ix["hard_negative_doc_ids"]]),
                                   "metadata_filters": r[ix["metadata_filters"]], "expected_route": r[ix["expected_route"]]}
wb.close()

x4 = json.load(open("storage/rag/x4/x4-eval.json", encoding="utf-8"))
x5 = json.load(open("storage/rag/x5v2/x5-eval.json", encoding="utf-8"))
d6 = json.load(open(S / "x6-diag.json", encoding="utf-8"))
cand = json.load(open("storage/rag/rerank/candidates.json", encoding="utf-8"))
x7 = json.load(open("storage/rag/x7/pilot-run.json", encoding="utf-8"))
e3 = {l.split("|")[1].strip(): l.strip() for l in open("ai/rag_e3/README.md", encoding="utf-8") if re.match(r"^\| G0\d\d ", l)}
load_environment(Path(".env.rag-local"))
eng = create_engine(os.environ["RAG_STRUCTURE_DATABASE_URL"], connect_args={"options": "-c default_transaction_read_only=on"})
with eng.connect() as c:
    D = {r.doc_key: dict(r._mapping) for r in c.execute(text(
        "select doc_key,document_number,title,document_type,evidence_type_code,version,approval_status,effective_from,"
        "product_code,lot_code,change_number,file_name,sha256 from documents"))}
eng.dispose()
pages = json.load(open(S / "x7-pages.json", encoding="utf-8"))
rr5 = {(r["query"], r["doc"]): r for r in x5["rank_rows"]}
hn5 = {(r["query"], r["doc"]): r for r in x5["hn_rows"]}
r6 = {(r["q"], r["doc"]): r for r in d6["rows"]}
cq = {e["query_id"]: e for e in cand["queries"]}
chunks = cand["chunks"]
x7r = {(r["query_id"], r["doc_key"]): r for r in x7["results"]}


def rep_chunk(qid, doc):
    e = cq[qid]
    o = next(((i + 1, d) for i, d in enumerate(e["rrf_order"]) if d["doc_key"] == doc), None)
    if not o:
        return None
    ch = chunks[str(o[1]["rep_chunk"])]
    return {"rank": o[0], "chunk": ch["chunk_ref"], "pages": f'{ch["page_start"]}-{ch["page_end"]}',
            "section": ch["section_path"], "text": ch["index_text"]}


def label(qid, d):
    g = gold[qid]
    return "정답" if d in g["relevant"] else ("Hard Negative" if d in g["hard_negatives"] else "X4-a Top10")


rows_q, rows_top, need, pdf_for = [], [], set(), {}
for qid in QIDS:
    g = gold[qid]
    top = x4["per_query"]["x4a100"][qid]["top10"]
    m = x4["per_query"]["x4a100"][qid]
    docs = sorted(set(g["relevant"]) | set(g["hard_negatives"]) | set(top))
    pdf_for[qid] = docs
    need |= set(docs)
    L = [f"# {qid} — {g['query']}", "", f"**선정 이유**: {WHY[qid]}", "",
         f"- 질문 유형: `{g['query_type']}` · 기대 응답 경로: `{g['expected_route']}` · metadata_filters: `{g['metadata_filters']}`",
         f"- Gold 정답 문서({len(g['relevant'])}): {', '.join(g['relevant'])}",
         f"- Hard Negative({len(g['hard_negatives'])}): {', '.join(g['hard_negatives']) or '없음'}",
         f"- X4-a 지표: Recall@5 {m['recall@5']:.3f} · Recall@10 {m['recall@10']:.3f} · MRR@10 {m['mrr@10']:.3f} · nDCG@10 {m['ndcg@10']:.3f}", "",
         "## X4-a Top 10 (BM25 Top100 + Dense Top100 청크 → 문서 RRF k=60)", "",
         "| 순위 | 문서 | 문서번호 | 제목 | 유형 | 라벨 |", "|---:|---|---|---|---|---|"]
    for i, d in enumerate(top, 1):
        lab = "정답" if d in g["relevant"] else ("Hard Negative" if d in g["hard_negatives"] else "")
        L.append(f"| {i} | {d} | {D[d]['document_number']} | {D[d]['title']} | {D[d]['document_type']} | {lab} |")
        rows_top.append({"query_id": qid, "rank": i, "doc_key": d, "document_number": D[d]["document_number"],
                         "title": D[d]["title"], "document_type": D[d]["document_type"], "gold_label": lab})
    L += ["", "## 정답·Hard Negative 문서 순위 (문서 단위; 청크 순위는 별도 칸)", "",
          "| 문서 | BM25 문서 순위 (Top100 청크 내) | Dense 문서 순위 (Top100 청크 내) | RRF 최종 순위 | RRF 점수 | 10위 RRF 점수 | 전체 깊이 BM25 / Dense 문서 순위 | 상위 청크 순위 BM25 / Dense |",
          "|---|---:|---:|---:|---:|---:|---|---|"]
    for d in g["relevant"] + g["hard_negatives"]:
        kind = "정답" if d in g["relevant"] else "HN"
        a, h, z = rr5.get((qid, d)), hn5.get((qid, d)), r6.get((qid, d))
        if kind == "정답":
            b = a["x4a_bm25"] if a and a["x4a_bm25"] is not None else "목록 밖"
            dn = a["x4a_dense"] if a and a["x4a_dense"] is not None else "목록 밖"
            rk = a["x4a"] if a and a["x4a"] is not None else "후보 밖"
        else:
            b = dn = "기록 없음"
            rk = h["x4a"] if h and h["x4a"] is not None else "후보 밖"
        sc = z["rrf_score"] if z else "기록 없음"
        s10 = z["rrf10_score"] if z else "기록 없음"
        full = f'{z["bm25_full"]} / {z["dense_full"]}' if z else "기록 없음"
        crk = f'{z["bm25_chunk_ranks"]} / {z["dense_chunk_ranks"]}' if z else "기록 없음"
        L.append(f"| {d} ({kind}) | {b} | {dn} | {rk} | {sc} | {s10} | {full} | {crk} |")
        rows_q.append({"query_id": qid, "query": g["query"], "doc_key": d, "label": kind, "x4a_bm25_doc_rank": b,
                       "x4a_dense_doc_rank": dn, "x4a_rrf_rank": rk, "x4a_rrf_score": sc, "in_x4a_top10": d in top,
                       "pdf": D[d]["file_name"]})
    L += ["", "- RRF 점수·전체 깊이 순위·청크 순위는 X4-a Top10 밖 정답 문서에 대해서만 X6 사전 진단에 기록되어 있습니다. 나머지는 '기록 없음'이며 추측하지 않았습니다.",
          "- Hard Negative의 BM25/Dense 개별 순위는 기존 결과에 저장되지 않았습니다.", "", "## 기존 실험 기록"]
    if qid in e3:
        L += ["", "**E3 사전 분석 (`ai/rag_e3/README.md`, Baseline N=50 기준)**", "",
              "| 질의 | R@5 | 유형 | 놓친 정답 (단계) | 주요 원인 |", "|---|---:|---|---|---|", e3[qid]]
    zs = [r6[(qid, d)] for d in g["relevant"] if (qid, d) in r6]
    if zs:
        L += ["", "**X6 사전 진단 (X4-a 기준, Top10 밖 정답)**", ""]
        for z in zs:
            L.append(f"- {z['doc']}: 이 문서보다 위(Top10)에 같은 유형 {z['above_same_type']}건, SOP {z['above_sop']}건, "
                     f"Hard Negative {z['above_hn']}건, 다른 정답 {z['above_relevant']}건. Scope 통과 {z['scope_allows']}.")
    hits = [(d, x7r[(qid, d)]) for d in docs if (qid, d) in x7r]
    if hits:
        L += ["", "**X7 파일럿 (GPT-4o-mini 관련성 등급 0~3, 비권위 LLM 출력 — 참고용, Gold 아님)**", "",
              "| 문서 | 라벨 | 등급 | 이유 |", "|---|---|---:|---|"]
        for d, r in hits:
            L.append(f"| {d} | {label(qid, d)} | {r['parsed']['relevance_grade']} | {r['parsed']['reason']} |")
    L += ["", "## 대표 청크 (Baseline N=50 기록, `storage/rag/rerank/candidates.json`)", "",
          "> X4-a(N=100)의 대표 청크는 저장되지 않았습니다. 아래는 Baseline(N=50) 문서 RRF가 문서를 대표로 쓴 청크입니다.", ""]
    for d in g["relevant"] + g["hard_negatives"]:
        rc = rep_chunk(qid, d)
        if rc:
            L += [f"### {d} — {rc['chunk']} (p.{rc['pages']}, {rc['section'] or '첫 청크'}; Baseline 순위 {rc['rank']})", "",
                  "```text", rc["text"].strip(), "```", ""]
        else:
            L += [f"### {d} — 기록 없음 (Baseline N=50 후보 밖)", ""]
    L += ["## 읽어야 할 PDF", ""] + [f"- `pdfs/{D[d]['file_name']}` — {d} {D[d]['title']} ({label(qid, d)})" for d in docs] + [""]
    (OUTDIR / f"{qid}.md").write_text("\n".join(L), encoding="utf-8")

man = []
for d in sorted(need):
    src = Path("backend/dummy_data") / D[d]["file_name"]
    dst = OUTDIR / "pdfs" / D[d]["file_name"]
    shutil.copyfile(src, dst)
    hs, hdst = H(src), H(dst)
    assert hs == hdst == D[d]["sha256"], d
    man.append({"doc_key": d, "file": f"pdfs/{D[d]['file_name']}", "sha256": hdst, "matches_source": hs == hdst,
                "matches_db": hdst == D[d]["sha256"], "pages": len(pages[d])})


def wcsv(name, rows):
    with open(OUTDIR / name, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


wcsv("questions_gold.csv", [{"query_id": q, "query": gold[q]["query"], "query_type": gold[q]["query_type"],
                             "expected_route": gold[q]["expected_route"], "metadata_filters": gold[q]["metadata_filters"],
                             "relevant_doc_ids": " | ".join(gold[q]["relevant"]),
                             "hard_negative_doc_ids": " | ".join(gold[q]["hard_negatives"]), "selection_reason": WHY[q]} for q in QIDS])
wcsv("gold_doc_ranks.csv", rows_q)
wcsv("x4a_top10.csv", rows_top)
cols = ("doc_key", "document_number", "title", "document_type", "evidence_type_code", "version", "approval_status",
        "effective_from", "product_code", "lot_code", "change_number", "file_name", "sha256")
wcsv("documents_metadata.csv", [{k: ("" if D[d][k] is None else str(D[d][k])) for k in cols} | {"pages": len(pages[d])} for d in sorted(need)])
wcsv("pdf_manifest.csv", man)

readme = ["# RAG 실패 원인 분석 패키지 (Dev 5문항)", "",
          "> SIMULATION / NOT FOR REGULATORY USE — 합성 데이터. Dev Gold만 포함하며 Holdout은 포함하지 않습니다. 기존 기록만 사용했습니다(새 검색·API 호출 없음).", "",
          "## 기준",
          "- 검색 조건 X4-a: BM25 Top100 + BGE-M3 Dense Top100 청크 → 문서 단위 RRF k=60, Scope ON(Gold metadata_filters), ACL 미적용(오프라인 실험)",
          "- 데이터: git `feb33fa`, PDF 109건 중 아래 문서 사본(SHA-256은 `pdf_manifest.csv`), Structure 청크 1,393개",
          "- 순위는 **문서 단위**입니다. 청크 순위는 별도 칸에만 적었습니다.",
          "- 기존 결과에 없는 점수·순위는 '기록 없음'으로 두었습니다. 대표 청크 원문은 Baseline(N=50) 기록입니다.",
          "- X7 LLM 등급은 비권위 참고 자료이며 Gold가 아닙니다. 문서 적격성·승인 판단도 아닙니다.",
          "- `documents_metadata.csv`에는 xlsx의 평가 전용 컬럼(정답셋 구분, 시나리오 관계, 의도된 오류 유형, 기대 오류 코드 등)을 넣지 않았습니다.", "",
          "## 파일", "| 파일 | 내용 |", "|---|---|",
          "| `G013.md`, `G020.md`, `G023.md`, `G025.md`, `G026.md` | 질문별 분석 보고서 |",
          "| `questions_gold.csv` | 질문 원문, Gold 정답, Hard Negative, 선정 이유 |",
          "| `gold_doc_ranks.csv` | 정답·HN 문서의 BM25/Dense/RRF 순위 (문서 단위) |",
          "| `x4a_top10.csv` | X4-a Top10 |", "| `documents_metadata.csv` | 포함 문서 메타데이터 (DB 정본 필드) |",
          "| `pdf_manifest.csv` | PDF SHA-256 (원본 파일·DB `documents.sha256`과 일치 확인) |",
          "| `pdfs/` | 원본 PDF 사본 (여러 질문에 나오는 문서도 한 번만 포함) |", "", "## 질문별로 읽을 PDF"]
for q in QIDS:
    readme += ["", f"### {q} — {gold[q]['query']}", f"선정 이유: {WHY[q]}", ""] + \
              [f"- {d}: `pdfs/{D[d]['file_name']}` ({label(q, d)})" for d in pdf_for[q]]
(OUTDIR / "README.md").write_text("\n".join(readme) + "\n", encoding="utf-8")

if ZIP.exists():
    ZIP.unlink()
with zipfile.ZipFile(ZIP, "w", zipfile.ZIP_DEFLATED) as z:
    for p in sorted(OUTDIR.rglob("*")):
        if p.is_file():
            z.write(p, p.relative_to(OUTDIR.parent))
want = {Path(m["file"]).name: m["sha256"] for m in man}
with zipfile.ZipFile(ZIP) as z:
    pdfs_in_zip = [n for n in z.namelist() if n.endswith(".pdf")]
    bad = [n for n in pdfs_in_zip if hashlib.sha256(z.read(n)).hexdigest() != want[Path(n).name]]
print(json.dumps({"zip": str(ZIP), "zip_bytes": ZIP.stat().st_size, "zip_sha256": H(ZIP), "questions": QIDS,
                  "pdfs": len(man), "pdfs_in_zip": len(pdfs_in_zip), "pdfs_per_question": {q: len(v) for q, v in pdf_for.items()},
                  "zip_pdf_hash_mismatch": bad, "files_in_package": len([p for p in OUTDIR.rglob('*') if p.is_file()])},
                 ensure_ascii=False, indent=1))
