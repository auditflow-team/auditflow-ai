"""G061–G110 hard negative 유형 라벨 (봉인 파일은 읽기만). 근거 = 문서더미 109건 '문서목록' 시트."""
import json, re, sys, datetime as dt
import openpyxl

GOLD, DOCS = sys.argv[1], sys.argv[2]
AUDIT_DATE = dt.datetime(2026, 11, 5)   # 문서목록 머리말의 감사일
UNAPPROVED = {"초안", "검토중", "미승인"}  # 메타데이터정의 '승인상태 해석' (신예림 확정)
NA = {"공통", "해당 없음", None, ""}

g = openpyxl.load_workbook(GOLD, read_only=True)["Gold Set"]
rows = list(g.values); Q = [dict(zip(rows[0], r)) for r in rows[1:] if r[0]]
d = list(openpyxl.load_workbook(DOCS, read_only=True)["문서목록"].values)
D = {r[0]: dict(zip(d[5], r)) for r in d[6:] if r[0]}

# 같은 문서의 다른 판: 문서번호 접미어 -OLD(구판)·-SIG(서명 검토본)·-DRAFT(검토본)는 원 문서번호로 묶음
def family(no): return re.sub(r"-(OLD|SIG|DRAFT)$", "", no or "")
def ver(v): return tuple(int(x) for x in re.findall(r"\d+", v or ""))
def ids(s): return [x.strip() for x in (s or "").split("|") if x.strip()]
FIELDS = [("제품ID", "product_id", "다른 제품"), ("Lot ID", "lot_id", "다른 Lot"), ("변경번호", "change_id", "다른 변경번호")]

out = []
for q in Q:
    rel = [D[i] for i in ids(q["relevant_doc_ids"])]
    flt = json.loads(q["metadata_filters"] or "{}")
    # 기준 범위: 문항 필터 → 없으면 정답 문서들이 같은 구체 값을 가질 때 그 값
    ref = {}
    for col, key, _ in FIELDS:
        if key in flt: ref[col] = (flt[key], "필터")
        else:
            vals = {r[col] for r in rel} - NA
            if len(vals) == 1 and all(r[col] not in NA for r in rel): ref[col] = (vals.pop(), "정답 문서")
    for hid in ids(q["hard_negative_doc_ids"]):
        h = D[hid]; types, why = [], []
        same = [r for r in rel if family(r["문서번호"]) == family(h["문서번호"]) and r["문서ID"] != h["문서ID"]]
        newer = [r for r in same if ver(r["버전"]) > ver(h["버전"])]
        older = [r for r in same if ver(r["버전"]) < ver(h["버전"])]
        if newer:
            types.append("구버전"); why.append(f"같은 문서({family(h['문서번호'])}) {h['문서번호']} {h['버전']} — 정답은 {', '.join(r['문서ID']+' '+r['문서번호']+' '+r['버전'] for r in newer)}")
        if h["승인상태"] in UNAPPROVED:
            types.append("미승인"); why.append(f"승인상태 '{h['승인상태']}'")
        end = h["효력 종료일"]
        if isinstance(end, dt.datetime) and end < AUDIT_DATE:
            types.append("효력 종료"); why.append(f"효력 종료일 {end:%Y-%m-%d} (감사일 {AUDIT_DATE:%Y-%m-%d} 이전)")
        for col, key, label in FIELDS:
            if col in ref and h[col] not in NA and h[col] != ref[col][0]:
                types.append(label); why.append(f"{col} {h[col]} ≠ 기준 {ref[col][0]}({ref[col][1]})")
        reviewed = [r for r in same if r["승인상태"] in UNAPPROVED and h["승인상태"] not in UNAPPROVED]
        if reviewed:  # 질문이 검토 중 사본 자체를 요청 (예: 전자서명 검토본)
            older = []
        if older:  # 요청이 구버전 자체인 문항 (예: v0.9를 달라는 질문)
            types.append("기타: 최신판(요청은 이전 판)"); why.append(f"같은 문서({family(h['문서번호'])}) {h['문서번호']} {h['버전']} — 질문이 이전 판을 요청, 정답 {', '.join(r['문서ID']+' '+r['문서번호']+' '+r['버전'] for r in older)}")
        if reviewed:
            types.append("기타: 정식 승인본(요청은 검토 중 사본)"); why.append(f"같은 문서({family(h['문서번호'])})의 승인본 {h['문서번호']} {h['버전']} — 정답은 '{reviewed[0]['승인상태']}' 사본 {reviewed[0]['문서ID']} {reviewed[0]['문서번호']}")
        if "공개 가능" not in (h["공개 구분"] or ""):
            types.append("기타: 공개 제한"); why.append(f"공개 구분 '{h['공개 구분']}'")
        if h["의도된 오류 유형"] in ("필수 첨부 누락", "원자료 일부 누락"):
            types.append(f"기타: {h['의도된 오류 유형']}"); why.append(f"의도된 오류 유형 '{h['의도된 오류 유형']}'")
        if not types:
            rt = {r["문서유형"] for r in rel}
            if h["문서유형"] in rt:
                types.append("기타: 유사 주제(같은 문서유형)"); kind = f"같은 문서유형 {h['문서유형']}"
            else:
                types.append("기타: 유사 주제(다른 문서유형)"); kind = f"문서유형 {h['문서유형']} ≠ 정답 {'/'.join(sorted(rt))}"
            why.append(f"{kind} · 범위·버전·승인·효력 모두 정상 — 본문 내용으로만 구분 ('{h['문서명']}' {h['문서번호']})")
        out.append({"question_id": q["query_id"], "doc_id": hid, "유형": " | ".join(types), "근거": " / ".join(why),
                    "_h": h, "_rel": rel})
json.dump([{k: v for k, v in o.items() if not k.startswith("_")} for o in out], open(sys.argv[3], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
for o in out:
    h = o["_h"]
    print(o["question_id"], o["doc_id"], "→", o["유형"], "::", o["근거"], "||", h["문서번호"], h["문서명"], h["버전"], h["승인상태"], h["제품ID"], h["Lot ID"], h["변경번호"], "| rel:", ",".join(r["문서ID"]+":"+r["문서번호"]+" "+r["버전"] for r in o["_rel"]))
