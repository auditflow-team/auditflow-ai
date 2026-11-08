"""Dev24 Gold change PROPOSAL (no label is changed). Inputs: gold-audit-dev24.json (+ DB metadata snapshot).
Outputs (new files, refuse overwrite): storage/rag/dev24/gold-change-proposal-dev24.{md,csv,json}."""
import csv, hashlib, json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"C:\Users\CHOIYJ\Desktop\auditflow-ai")
S = Path(__file__).parent
OUT = ROOT / "storage" / "rag" / "dev24"
A = json.load(open(OUT / "gold-audit-dev24.json", encoding="utf-8"))
META = json.load(open(S / "gold-proposal-meta.json", encoding="utf-8"))
OV = json.load(open(OUT / "gold-overlay.json", encoding="utf-8"))
NEUTRAL = OV["neutral_documents"]
PQ = A["per_query"]

# ------------------------------------------------ overrides of the default rule (manual decisions to propose)
# default: Gold CONFIRMED/SUPPORTING -> keep Relevant; missing DIRECT -> Relevant; PARTIAL -> Neutral;
#          missing SUPPORTING -> no change (except HN -> Neutral)
# value: (proposed_label, scenario_label, confidence, reason, hold_reason, decision_id)
O = {
 ("G005", "DOC-057"): ("Relevant 유지 (선택: Neutral)", "Relevant", "중", "계획서라 함량값이 없음. 직접 근거는 아니고 시점·기준을 정한 보조 문서", "직접 근거만 Relevant로 둘지에 대한 정책 결정(D10)에 따름", "D10"),
 ("G005", "DOC-056"): ("Neutral", "Neutral", "중", "HN으로 지정됐지만 0·4·8주 함량값이 있음(2주 없음). 오답 문서로 볼 근거가 약함", "보고서 vs 원자료 구분을 HN 의도로 볼지는 사용자 판단", "D1"),
 ("G007", "DOC-064"): ("Relevant", "Relevant", "중", "STB-0112: 16주까지의 최신 요약(효력일 2025-12-01). DOC-060 p2에 '최신 STB-0112 상태를 확인해야 한다'고 적혀 있음", "'현재까지'를 최신 요약으로 볼지 STB-0107 보고서로 한정할지(D7)", "D7"),
 ("G009", "DOC-077"): ("Relevant", "Relevant", "중", "CAPA 문서가 조사 결론(수기 Lot 전사 오류·독립 대조 미흡)을 인용", "조사 원문이 아닌 CAPA의 인용이므로 보조로 볼 여지", "D1"),
 ("G010", "DOC-106"): ("Relevant", "Relevant", "상", "P-01 L-2507 RM-17 칭량·불출 기록 자체(불출 RM-17/L-2507, 실제량 12.498 kg)", "DOC-071과의 기록 범위 충돌(D4)은 별개로 확인 필요", "D4"),
 ("G011", "DOC-023"): ("Relevant 유지 (선택: Neutral)", "Relevant", "하", "CoA와 승인의 관계를 직접 말하는 문장이 없음. 변경 승인 단계 근거로만 보조", "D10 정책", "D10"),
 ("G011", "DOC-091"): ("Relevant 유지 (선택: Neutral)", "Relevant", "하", "투입은 QA 자재 상태를 확인한 뒤라는 보조 근거만 있음", "D10 정책", "D10"),
 ("G012", "DOC-006"): ("Relevant 유지", "Relevant", "중", "SOP 예시 기준(연속 3개 Lot, 불일치 0건)이 CAPA 기록과 같음. 절차 근거", "", "D10"),
 ("G013", "DOC-071"): ("Neutral", "Neutral", "중", "HN 지정. 'CAPA-2507-01이 DEV-2507-03의 반복 방지 CAPA'라는 연결 정보가 두 기록의 관계를 판단하는 보조 근거", "질문 처리 방식(D6)에 따름", "D6"),
 ("G015", "DOC-021"): ("Relevant 유지", "Relevant", "중", "네 사건 중 2개 날짜. 순서를 조립하는 데 필요", "", "D10"),
 ("G015", "DOC-036"): ("Relevant 유지", "Relevant", "중", "계획 승인·결과 승인 날짜", "", "D10"),
 ("G015", "DOC-037"): ("Relevant 유지", "Relevant", "중", "계획 승인 날짜", "", "D10"),
 ("G021", "DOC-021"): ("Relevant", "Relevant", "중", "공급처 변경 기록서의 통제 항목 '라벨-CoA-주문서 대조'. 실제 수행 기록이 아니라 계획된 통제", "'어떻게 확인했어'에 계획 통제를 포함할지", "D8"),
 ("G021", "DOC-094"): ("Relevant 유지 (선택: Neutral)", "Relevant", "하", "CoA 검토 항목만 있고 라벨 정보는 없음(overlay에서 사용자가 추가한 문서)", "D10 정책", "D10"),
 ("G022", "DOC-006"): ("Relevant", "Relevant", "하", "질문 전제('내부 코드가 외부 라벨에 안 보임')와 글자 그대로 맞는 유일한 문서. 다만 SOP 예시이고 Lot 기록이 아님", "질문 전제 처리(D5)에 종속. 질문을 사건 기준으로 고치면 불필요", "D5"),
 ("G023", "DOC-094"): ("Neutral (또는 Unlabeled)", "Neutral", "상(근거 부재)", "4쪽 전체에 'RM17-SPEC'이나 규격 버전 값이 없음", "사용자가 이전에 유지하기로 결정한 문서. 재결정 필요(D2)", "D2"),
 ("G024", "DOC-100"): ("Neutral", "Neutral", "상", "상호참조 인덱스. 다른 제품·Lot 적용 여부에 대한 문장이 없고, p1에 '인덱스는 원본 승인이나 완전성 평가가 아니다'라고 적혀 있음", "", "D3"),
 ("G027", "DOC-077"): ("Relevant 유지", "Relevant", "중", "CAPA 완료(종결) 기록 자체. '한 문서로 볼 수 있나'에 대한 비교 대상", "", "D10"),
}
DEC_OF = {"DIRECT": "D8", "PARTIAL": "D9"}
HN_DECISION = "D1"

def scope(doc, filters):
    m = META[doc]; out = []
    key = {"change_id": "change", "product_id": "product", "lot_id": "lot"}
    for f, v in filters:
        if f in key:
            dv = m[key[f]]
            out.append(f"{f}={v}: " + ("공통/NULL(필터 통과)" if dv is None else ("일치" if dv == v else f"불일치({dv})")))
        elif f == "approval_status":
            out.append(f"상태 {m['status']}")
        else:
            out.append(f"{f}={v}: {m['type']}")
    return f"{m['product'] or '-'} / {m['lot'] or '-'} / {m['change'] or '-'} / {m['version']} / {m['status']} — " + "; ".join(out)

rows = []
for q, v in PQ.items():
    hn = set(v["hard_negatives"]); neu = set(NEUTRAL.get(q, []))
    cur = lambda d: "Relevant" if d in v["gold"] else "Hard Negative" if d in hn else "Neutral" if d in neu else "Unlabeled"
    items = [(x, "gold") for x in v["gold_docs"]] + [(x, "miss") for x in v["missing_candidates"]]
    for x, src in items:
        d = x["doc"]; c = cur(d)
        kind = ({"CONFIRMED": "직접", "SUPPORTING": "보조", "SUSPECT": "근거 없음"}[x["verdict"]] if src == "gold"
                else {"DIRECT": "직접", "PARTIAL": "부분", "SUPPORTING": "보조"}[x["strength"]])
        if (q, d) in O:
            prop, scen, conf, reason, hold, dec = O[(q, d)]
        elif src == "gold":
            prop, scen, conf, reason, hold, dec = "Relevant 유지", "Relevant", "상", "원문에 직접 근거가 있음", "", ""
        elif x["strength"] == "DIRECT":
            prop, scen, conf = "Relevant", "Relevant", "상"
            reason, hold = x["reason"], ""
            dec = HN_DECISION if c == "Hard Negative" else DEC_OF["DIRECT"]
        elif x["strength"] == "PARTIAL":
            prop, scen, conf, reason, hold, dec = "Neutral", "Neutral", "중", x["reason"], "부분 답변을 Neutral로 둘지 정책(D9)", "D9"
        else:
            if c == "Hard Negative":
                prop, scen = "Neutral", "Neutral"
            else:
                prop, scen = f"{c} (변경 없음)", c
            conf, reason, hold, dec = "중", x["reason"] + " — 보조 증빙이라 라벨 추가는 제안하지 않음", "", ""
        changed = scen != c
        ev = x["evidence"]
        rows.append({"query_id": q, "query": v["query"], "overlay_modified": v["overlay_modified"], "doc": d,
                     "document_number": META[d]["number"], "pdf_file": META[d]["file"],
                     "pages": ",".join(str(e["page"]) for e in ev), "evidence": " | ".join(f"p{e['page']}: {e['quote']}" for e in ev),
                     "evidence_kind": kind, "current_label": c, "proposed_label": prop, "scenario_label": scen,
                     "is_change": changed, "reason": reason, "scope_fit": scope(d, v["filters"]),
                     "confidence": conf, "hold_reason": hold, "decision_id": dec})

# sanity: every current Gold doc covered; HN conflicts are all present
for q, v in PQ.items():
    assert {r["doc"] for r in rows if r["query_id"] == q and r["current_label"] == "Relevant"} == set(v["gold"]), q
assert sum(1 for r in rows if r["current_label"] == "Hard Negative" and r["scenario_label"] == "Relevant") == 8

# ------------------------------------------------ per-query summary & Top5 feasibility (hypothetical)
QISSUE = {
 "G007": "질문 모호: '현재까지'가 STB-0107 보고서를 뜻하는지, 최신 STB-0112 요약을 뜻하는지 불분명",
 "G010": "기록 간 범위 충돌: DOC-071 '불출·계량·제조 투입 기록 없음' vs DOC-091·106의 RM-17/L-2507 12.498 kg 칭량 기록. 두 기록의 범위(격리 용기 1개 vs Lot 전체) 관계가 원문에 없음 → 합성 데이터 검수 필요",
 "G013": "원문으로 답을 확정할 수 없음: 두 CAPA 기록의 관계를 적은 문장이 없음(문서번호·승인일 차이만 확인 가능)",
 "G022": "질문 전제 오류 가능성: 원문 사건은 내부 전사 라벨의 Lot 코드 '불일치'이며 '외부 라벨에 내부 코드가 안 보임'이 아님",
 "G023": "질문 표현 문제: '최신'이라는 말이 원문에 없고, 코퍼스에 RM17-SPEC 규격서 원본이 없음(개정 비교·변경 기록으로만 v2.0 확인)",
}
SPLIT = {
 "G007": "분리 검토: (a) STB-0107 보고서 결론·승인일 / (b) 최신 요약(STB-0112)",
 "G010": "데이터 검수 결과에 따라 유지 / (a) 격리 용기 투입 여부, (b) L-2507 RM-17 칭량 기록으로 분리",
 "G013": "제외 또는 기대 답변을 '관계 미기재 — 문서번호·승인일이 다름'으로 명시한 뒤 유지",
 "G022": "질문 문구 수정(사건 기준) 또는 제외. 문구를 고치면 DOC-006 추가는 불필요",
 "G023": "문구를 '현재 적용 규격 버전'으로 바꾸는 것을 검토(질문 수정은 사용자 승인 사항)",
}
perq = {}
for q, v in PQ.items():
    R = [r for r in rows if r["query_id"] == q]
    cur_rel = sorted(v["gold"]); new_rel = sorted(r["doc"] for r in R if r["scenario_label"] == "Relevant")
    new_hn = sorted((set(v["hard_negatives"]) - {r["doc"] for r in R if r["scenario_label"] != "Hard Negative" and r["current_label"] == "Hard Negative"}))
    new_neu = sorted(set(NEUTRAL.get(q, [])) | {r["doc"] for r in R if r["scenario_label"] == "Neutral"})
    perq[q] = {"query": v["query"], "overlay_modified": v["overlay_modified"], "current_relevant": cur_rel,
               "keep": sorted(r["doc"] for r in R if r["current_label"] == "Relevant" and r["scenario_label"] == "Relevant"),
               "exclude_review": sorted(r["doc"] for r in R if r["current_label"] == "Relevant" and r["scenario_label"] != "Relevant"),
               "add_review": sorted(r["doc"] for r in R if r["current_label"] != "Relevant" and r["scenario_label"] == "Relevant"),
               "neutral_review": sorted(r["doc"] for r in R if r["current_label"] != "Neutral" and r["scenario_label"] == "Neutral"),
               "hn_conflicts": sorted(r["doc"] for r in R if r["current_label"] == "Hard Negative"),
               "question_issue": QISSUE.get(q, "없음"), "split_or_exclude": SPLIT.get(q, "불필요"),
               "scenario": {"relevant": new_rel, "hard_negatives": new_hn, "neutral": new_neu,
                            "n_relevant_current": len(cur_rel), "n_relevant_scenario": len(new_rel),
                            "recall5_upper_current": min(1, 5 / len(cur_rel)), "recall5_upper_scenario": min(1, 5 / len(new_rel))}}
mean = lambda xs: round(sum(xs) / len(xs), 4)
feas = {"note": "가상 시나리오: 모든 제안을 승인한 경우. 선택 항목은 기본값(유지)으로 계산. 검색은 실행하지 않음",
        "n_relevant_current_total": sum(p["scenario"]["n_relevant_current"] for p in perq.values()),
        "n_relevant_scenario_total": sum(p["scenario"]["n_relevant_scenario"] for p in perq.values()),
        "queries_with_6plus_relevant": [q for q, p in perq.items() if p["scenario"]["n_relevant_scenario"] >= 6],
        "queries_with_5_relevant": [q for q, p in perq.items() if p["scenario"]["n_relevant_scenario"] == 5],
        "recall5_upper_macro_current": mean([p["scenario"]["recall5_upper_current"] for p in perq.values()]),
        "recall5_upper_macro_scenario": mean([p["scenario"]["recall5_upper_scenario"] for p in perq.values()]),
        "hard_negatives_total_current": sum(len(PQ[q]["hard_negatives"]) for q in PQ),
        "hard_negatives_total_scenario": sum(len(p["scenario"]["hard_negatives"]) for p in perq.values()),
        "distribution_scenario": {str(n): sum(1 for p in perq.values() if p["scenario"]["n_relevant_scenario"] == n) for n in range(1, 7)}}

DECISIONS = [
 ("D1", "Hard Negative 충돌 처리", "HN으로 지정됐지만 원문에 답이 있는 8건(G001 DOC-023, G008 DOC-072, G009 DOC-071·077, G011 DOC-021, G012 DOC-077, G022 DOC-077, G023 DOC-022)과 부분 답 1건(G005 DOC-056)", "8건 HN→Relevant, DOC-056 HN→Neutral (G009 DOC-077은 신뢰도 중)"),
 ("D2", "G023 DOC-094", "근거 문장이 없음. 이전에 유지하기로 결정한 문서", "Relevant→Neutral. 유지한다면 근거 없음을 overlay 메모에 기록"),
 ("D3", "G024 DOC-100", "참조 인덱스라 범위 문장이 없음. DOC-022 p1에 직접 근거", "DOC-100 Relevant→Neutral, DOC-022 추가"),
 ("D4", "G010 기록 범위 충돌", "DOC-071(투입 기록 없음) vs DOC-091·106(12.498 kg 칭량)", "합성 문서 최종 검수자(유수환)에게 확인 요청. 결과가 나올 때까지 G010 지표는 별도 표기"),
 ("D5", "G022 질문 전제", "원문 사건은 코드 '불일치'이며 '안 보임'이 아님", "질문 문구 수정 또는 제외 중 선택. 문구를 그대로 두면 DOC-006 추가(신뢰도 하)"),
 ("D6", "G013 답 확정 불가", "두 CAPA 기록의 관계를 적은 문장이 없음", "기대 답변을 '관계 미기재, 별개 문서번호·승인일'로 명시하고 유지하거나 Dev 평가에서 제외"),
 ("D7", "G007 '현재까지' 해석", "STB-0107 보고서 vs 최신 STB-0112 요약", "DOC-064 추가(Relevant) 또는 질문 분리"),
 ("D8", "누락 직접 근거 추가", "Unlabeled 직접 근거 12건: G001 022·045, G002 022, G004 042, G010 106, G011 104, G021 021·077, G022 006, G023 없음, G024 022, G025 021, G007 064", "신뢰도 상 항목부터 Relevant 추가"),
 ("D9", "부분 답변 처리 정책", "G005 DOC-061·064(부분 시점 값)", "Neutral(평가에서 제외). Relevant로 넣으면 Recall 분모가 커짐"),
 ("D10", "보조 Gold 문서 정책", "현재 Gold 중 직접 근거가 아닌 9건(G005 057, G011 023·091, G012 006, G015 021·036·037, G021 094, G027 077)", "기본은 유지. 직접 근거만 Relevant로 두는 정책을 택하면 G011 023·091, G021 094, G005 057을 Neutral로"),
 ("D11", "적용 위치", "실험 overlay(storage, Git 제외)만 바꿀지, xlsx Gold Set(동결 시험셋)까지 바꿀지", "1단계: 새 파일 gold-overlay-v2.json(기존 v1 보존). 2단계: xlsx 반영은 ownership.md §142에 따라 최윤지·신예림 합의 + ADR 기록"),
]
# D8 list text generated from data to avoid drift
d8 = [f"{r['query_id']} {r['doc']}" for r in rows if r["current_label"] == "Unlabeled" and r["scenario_label"] == "Relevant"]
DECISIONS[7] = ("D8", "누락 직접 근거 추가", f"Unlabeled 문서를 Relevant로 추가하는 {len(d8)}건: " + ", ".join(d8), "신뢰도 상 항목부터 추가. 중·하는 개별 결정")

# ------------------------------------------------ write
paths = {k: OUT / f"gold-change-proposal-dev24.{k}" for k in ("md", "csv", "json")}
for p in paths.values():
    if p.exists(): raise SystemExit(f"{p.name} exists; refusing to overwrite")
src_sha = hashlib.sha256((OUT / "gold-audit-dev24.json").read_bytes()).hexdigest()
ov_sha = hashlib.sha256((OUT / "gold-overlay.json").read_bytes()).hexdigest()
paths["json"].write_text(json.dumps({"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    "status": "PROPOSAL — 승인 전. Gold·overlay·질문 변경 없음", "source_audit_sha256": src_sha, "overlay_v1_sha256": ov_sha,
    "label_vocabulary": {"Relevant": "정답(채점 대상)", "Hard Negative": "혼동 유발 오답", "Neutral": "순위에서 제거 후 채점(정답도 오답도 아님)", "Unlabeled": "라벨 없음"},
    "decisions": [dict(zip(("id", "title", "issue", "recommendation"), d)) for d in DECISIONS],
    "top5_feasibility": feas, "per_query": perq, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
cols = ["query_id", "query", "doc", "current_label", "proposed_label", "scenario_label", "is_change", "evidence_kind", "reason",
        "pdf_file", "pages", "evidence", "scope_fit", "confidence", "hold_reason", "decision_id", "document_number", "overlay_modified"]
with open(paths["csv"], "w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=cols); w.writeheader()
    for r in rows: w.writerow({k: r[k] for k in cols})

L = ["# Dev24 Gold 변경 제안서 (승인 전)", "",
     f"담당: 최윤지 · 생성 {datetime.now(timezone.utc).date()} · SIMULATION / NOT FOR REGULATORY USE", "",
     "> 이 문서는 제안일 뿐입니다. Gold·overlay·질문은 바뀌지 않았습니다. 라벨은 PDF 원문 근거로만 제안했고, 검색 점수에 미치는 영향은 고려하지 않았습니다.",
     f"> 근거: `gold-audit-dev24.json` (SHA-256 `{src_sha[:12]}…`), overlay v1 `{ov_sha[:12]}…`.", "",
     "라벨 정의: **Relevant** 정답 · **Hard Negative** 혼동 오답 · **Neutral** 순위에서 제거한 뒤 채점 · **Unlabeled** 라벨 없음", "",
     "## 1. 질문별 정리 (24개)", "",
     "| G-ID | 현재 Gold | 유지 | 제외 검토 | 추가 검토 | Neutral 검토 | HN 충돌 | 질문 자체 문제 |", "|---|---|---|---|---|---|---|---|"]
j = lambda xs: ", ".join(x.replace("DOC-", "") for x in xs) or "-"
for q, p in perq.items():
    L.append(f"| {q}{' *' if p['overlay_modified'] else ''} | {j(p['current_relevant'])} | {j(p['keep'])} | {j(p['exclude_review'])} | {j(p['add_review'])} | {j(p['neutral_review'])} | {j(p['hn_conflicts'])} | {'있음' if q in QISSUE else '-'} |")
L += ["", "`*` = overlay에서 이미 수정된 질문. 문서 번호는 DOC- 생략.", "",
      "## 2. 변경 제안표 (라벨이 바뀌는 항목)", "",
      "| G-ID | 문서 | 현재 → 제안 | 근거 성격 | PDF · 쪽 | 근거 문장 | 제품/Lot/변경/버전/상태 | 신뢰도 | 보류 사유 | 결정 |", "|---|---|---|---|---|---|---|---|---|---|"]
for r in rows:
    if r["is_change"]:
        L.append(f"| {r['query_id']} | {r['doc']} | {r['current_label']} → **{r['scenario_label']}** | {r['evidence_kind']} | {r['pdf_file']} · p{r['pages']} | {r['evidence'].replace(' | ', '<br>')} | {r['scope_fit']} | {r['confidence']} | {r['hold_reason'] or '-'} | {r['decision_id']} |")
L += ["", "변경 사유와 라벨을 바꾸지 않는 항목(유지 48건, 보조 증빙 기록)은 CSV/JSON의 `reason`·`proposed_label`에 있습니다.", "",
      "## 3. 우선 검토 대상", ""]
FOCUS = [
 ("G010 — 기록 간 범위 충돌", "DOC-071 p2 '불출·계량·제조 투입 기록 없음', '검색된 불출·제조 기록에서 P-01 투입은 확인되지 않아'. 반면 DOC-091 p2 'RM-17 / L-2507 12.498 kg', DOC-106 p2 '실제량 칭량 결과 12.498 kg'. DOC-071은 6개 용기 중 1개가 불일치였고 해당 자재를 격리했다고 기록하지만, 투입된 12.498 kg이 나머지 용기에서 나온 것인지는 어느 문서에도 없음. → 라벨로 해결할 문제가 아니라 데이터 정합성 문제. DOC-106은 직접 근거이므로 추가를 제안하고, 충돌은 합성 문서 검수자에게 확인을 요청(D4). 검수 전까지 G010 결과는 별도로 표기."),
 ("G022 — 질문 전제 오류", "질문: '내부 자재 코드가 외부 라벨에 안 보였을 때'. 사건 문서(DOC-071·072)는 내부 전사 라벨의 Lot 코드 '불일치'(S250806-10 vs S250806-01)를 다룸. 전제와 글자 그대로 맞는 것은 DOC-006(SOP) 예시 '공급업체 라벨 양식의 내부 코드 누락'뿐. 질문을 사건 기준으로 고치면 Gold는 071·072(+HN 충돌인 077)이고, 그대로 두면 006 추가를 검토(D5). 질문을 고치는 것 자체가 사용자 승인 사항."),
 ("G023 — 최신 규격과 DOC-094", "DOC-094는 4쪽 전체에 'RM17-SPEC'이 없음(p1 '품목 규격 버전 …을 함께 확인하도록 구성했으며'는 항목 안내일 뿐). 코퍼스에 RM17-SPEC 규격서 원본이 없고 '최신'이라는 말도 원문에 없음. v2.0은 DOC-021 p2 '…RM17-SPEC v2.0 적용을 포함한다', DOC-027 p1 'RM17-SPEC v1.4와 v2.0의 … 차이'로 확인됨. DOC-022(HN)도 p1 'RM17-SPEC v1.4를 v2.0으로 개정'으로 같은 수준의 근거 → HN 충돌. 제안: 094 Neutral, 022 Relevant, 질문 문구 검토(D2)."),
 ("G024 — DOC-100 vs DOC-022", "DOC-100(RECON-2507)은 DOC-021/023을 가리키는 상호참조 표이며 p1에 '인덱스는 원본 승인이나 완전성 평가가 아니다'라고 적혀 있음. 질문(다른 제품·Lot 적용 여부)에 대한 문장 없음. DOC-022 p1 '평가 경계는 P-01 및 평가 Lot L-2507이며 다른 제품과 Lot에 자동 확대하지 않는다'는 직접 답. 제안: 100 → Neutral, 022 → Relevant(D3). DOC-022는 G014에서도 Relevant라 충돌 없음."),
 ("G013 — CAPA 문서 동일성", "DOC-073(DEV-2507-03-CAPA, 기준일 2025-09-01)과 DOC-077(CAPA-2507-01, 효력 2025-09-10)은 둘 다 DEV-2507-03 후속 CAPA. DOC-073 본문에는 CAPA-2507-01 언급이 없고, DOC-077에는 DEV-2507-03-CAPA 언급이 없음. DOC-071 p4는 'CAPA-2507-01 반복 방지를 위한 공급자·입고 식별 CAPA'라고만 기록. 원문으로는 '같다/다르다'를 확정할 수 없음 → 답을 판단하지 않고 보류. Gold 2건은 유지, DOC-071은 HN→Neutral을 제안하고, 질문을 제외할지 기대 답변을 명시할지는 D6."),
 ("G007 — 최신 안정성 요약", "DOC-056 p1: '8주 시점까지의 초기 경향만 설명…', '보고서 승인일 2025-10-01'. DOC-064 p1: 16주까지의 요약, 효력일 2025-12-01. DOC-060 p2: '최종 질문에는 승인된 STB-0107 및 최신 STB-0112 상태를 확인해야 한다'. '현재까지'를 최신으로 읽으면 064도 정답. 제안: 064 추가(신뢰도 중) 또는 질문 분리(D7)."),
 ("G008 / G009 / G012 — Hard Negative 충돌", "G008: DOC-072 p1 '…코드가 일치하지 않는 점이 발견됐다'(직접). G009: DOC-071 p2 '조사 가설은 수기 전사 과정의 오류와 독립 대조 통제 부재'(직접), DOC-077 p1 '조사에서 확인된 수기 Lot 전사 오류…'(CAPA의 인용, 신뢰도 중). G012: DOC-077 p2 '효과성 기준은 (1) SUP-02 연속 3개 입고 Lot에서 … 불일치 0건'(가장 구체적인 직접 근거)인데, 같은 문서가 G028에서는 Relevant라 질문 간 라벨이 일관되지 않음. HN이 '사건 보고서 vs 조사 기록 vs CAPA' 같은 문서 유형 구분을 시험하려던 의도였다면, 그 의도를 질문 문구에 반영하지 않는 한 원문 기준으로는 정답. 제안: 모두 HN→Relevant(D1)."),
]
for t, body in FOCUS:
    L += [f"### {t}", "", body, ""]
f_ = feas
L += ["## 4. Top5 평가 가능성 (가상 시나리오)", "",
      f"- 가정: 제안을 모두 승인하고, '선택' 항목은 기본값(유지)으로 둠. 검색은 실행하지 않음.",
      f"- 정답 문서 합계: 현재 {f_['n_relevant_current_total']} → 시나리오 {f_['n_relevant_scenario_total']}. Hard Negative 합계: {f_['hard_negatives_total_current']} → {f_['hard_negatives_total_scenario']}",
      f"- 정답 6개 이상인 질문: {', '.join(f_['queries_with_6plus_relevant']) or '없음'}. 정답이 정확히 5개인 질문: {', '.join(f_['queries_with_5_relevant']) or '없음'}",
      f"- Top5 Recall 이론적 상한(macro, 질문별 min(1, 5/정답 수)): 현재 {f_['recall5_upper_macro_current']} → 시나리오 {f_['recall5_upper_macro_scenario']}",
      "- 정답 수 분포(시나리오): " + ", ".join(f"{n}개 {c}문항" for n, c in f_["distribution_scenario"].items() if c), "",
      "| G-ID | 현재 정답 수 | 시나리오 정답 수 | R@5 상한(시나리오) | 분리/제외 검토 |", "|---|---:|---:|---:|---|"]
for q, p in perq.items():
    s = p["scenario"]; L.append(f"| {q} | {s['n_relevant_current']} | {s['n_relevant_scenario']} | {s['recall5_upper_scenario']:.2f} | {p['split_or_exclude']} |")
L += ["", "해석: 정답이 5개를 넘는 질문이 없으므로 Top5에서 Recall 1.0이 이론적으로 가능하다. 다만 G011·G021은 정답이 5개라 Top5 전체가 정답이어야 하므로, 실제 상한보다 MRR·nDCG·HN@5를 함께 봐야 한다. 정답 수가 늘면 기존 결과와 Recall@5를 직접 비교할 수 없으므로 v1과 v2를 나란히 보고한다.", "",
      "## 5. 사용자가 승인해야 할 결정", "", "| ID | 결정 | 쟁점 | 권고 |", "|---|---|---|---|"]
for d in DECISIONS: L.append(f"| {d[0]} | {d[1]} | {d[2]} | {d[3]} |")
L += ["", "## 6. 변경 승인 후 재평가 절차", "",
      "1. **결정 기록**: D1~D11 각각에 승인·반려·보류를 적는다. 라벨 결정은 PDF 근거로만 하고, 재채점 결과를 본 뒤 라벨을 다시 바꾸지 않는다(평가 누수 방지).",
      "2. **새 overlay 작성**: 승인된 항목만 반영해 `storage/rag/dev24/gold-overlay-v2.json`을 **새 파일**로 만든다. v1(`a4bc62f4…`)은 그대로 두고, v2에 결정 ID·근거 쪽·SHA-256을 기록한다. Hard Negative 변경은 overlay에 `hard_negative_overrides` 항목을 새로 두어 표현한다(v1에는 없는 필드이므로 채점 코드가 읽도록 하는 작은 수정이 필요하며, 이 작업도 승인 후 진행).",
      "3. **질문 처리**: 질문 문구 수정(G022·G023)이나 분리(G007·G010)를 승인했다면 Dev 질문 ID를 바꾸지 않고 `G022a`처럼 새 ID로 overlay에 추가하고, 원 질문은 제외 목록에 사유와 함께 남긴다. Holdout 질문은 건드리지 않는다.",
      "4. **재채점(검색 재실행 없음)**: 저장된 순위 `x9-full-rrf-order.json`(X4-a·X8-c, Reranker 전)을 v2 라벨로 다시 채점한다. Neutral은 순위에서 먼저 제거한다. 지표: R@5·R@10·MRR@10·nDCG@10·HN@5·HN@10, 질문별 표. 결과는 새 파일(`*-dev24v2-eval.json`)로 저장한다.",
      "5. **비교 보고**: v1과 v2 지표를 나란히 보고하고, 라벨 변경으로 바뀐 질문을 따로 표시한다. X4-a Baseline v1 수치(R@10 0.8819)는 계속 유지·인용한다.",
      "6. **G010 데이터 검수**: 합성 문서 최종 검수자(유수환)의 답변이 오기 전까지 G010은 '데이터 확인 중'으로 표기하고, G010을 넣은 지표와 뺀 지표를 함께 보고한다.",
      "7. **xlsx 반영(선택)**: overlay v2 결과가 안정적이면 xlsx Gold Set 반영을 별도 제안한다. ownership.md §142에 따라 최윤지·신예림이 합의하고 ADR에 기록한 뒤 PR로 반영한다(Hard Negative·적격성 라벨과 맞물리는 부분은 신예림 확인).",
      "8. 그 뒤에 X11 등 검색 개선 실험을 재개할지 결정한다.", "",
      "## 한계", "",
      "- 직접/보조 구분, 신뢰도(상·중·하)는 검토자 판단입니다. 근거 문장은 PDF 파싱 텍스트와 일치함을 이전 검증에서 확인했지만, 표가 많은 쪽은 추출 순서가 섞일 수 있습니다.",
      "- Top5 상한은 정답 수만으로 계산한 이론값이며 실제 검색 성능 예측이 아닙니다.", "",
      "파일: `gold-change-proposal-dev24.md` / `.csv`(행 단위 전체 {} 행) / `.json`".format(len(rows))]
paths["md"].write_text("\n".join(L) + "\n", encoding="utf-8")
print(json.dumps(feas, ensure_ascii=False, indent=1))
print("rows", len(rows), "changes", sum(r["is_change"] for r in rows))
for q, p in perq.items(): print(q, p["scenario"]["n_relevant_current"], "->", p["scenario"]["n_relevant_scenario"], "| +", p["add_review"], "| -", p["exclude_review"], "| N", p["neutral_review"])
