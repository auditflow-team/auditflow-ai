"""Gold v2 final-review pack (no label applied). Input: gold-change-proposal-dev24.json. New files only."""
import csv, hashlib, json
from datetime import datetime, timezone
from pathlib import Path

OUT = Path(r"C:\Users\CHOIYJ\Desktop\auditflow-ai\storage\rag\dev24")
PR = json.load(open(OUT / "gold-change-proposal-dev24.json", encoding="utf-8"))
CH = [r for r in PR["rows"] if r["is_change"]]
assert len(CH) == 26

# (class, pre-approval check, linked decisions)
K = {
 ("G001", "DOC-022"): ("A", "영향평가(기록일 2025-07-15, 승인 전 작성)도 '전후 정보' 근거로 인정할지만 확인", ["D8"]),
 ("G001", "DOC-045"): ("A", "없음 (VR-0423 변경 전후 비교표, CHG-2507/P-01/L-2507 일치)", ["D8"]),
 ("G001", "DOC-023"): ("A", "HN 지정 의도가 '승인 기록 ≠ 변경 기록' 구분이었는지 확인. 원문에는 답이 그대로 있음", ["D1"]),
 ("G002", "DOC-022"): ("A", "없음 (두 날짜와 의미를 직접 명시)", ["D8"]),
 ("G004", "DOC-042"): ("A", "없음 (G029 overlay에서 이미 Relevant로 둔 문서. 두 질문 일관성)", ["D8"]),
 ("G005", "DOC-056"): ("C", "부분 답(0·4·8주, 2주 없음)을 HN·Neutral·Relevant 중 무엇으로 둘지", ["D1", "D9"]),
 ("G005", "DOC-061"): ("C", "부분 답(8주 값 없음)을 Neutral로 둘지 Relevant로 둘지", ["D9"]),
 ("G005", "DOC-064"): ("C", "부분 답(2주 없음)을 Neutral로 둘지 Relevant로 둘지", ["D9"]),
 ("G007", "DOC-064"): ("B", "'현재까지'의 의도(STB-0107 보고서 vs 최신 STB-0112) — 질문 작성자 확인", ["D7"]),
 ("G008", "DOC-072"): ("A", "HN 의도가 '사건 보고서 vs 조사 기록' 구분이었는지 확인. 조사 기록도 발견 사실을 직접 서술", ["D1"]),
 ("G009", "DOC-071"): ("A", "원문은 '조사 가설'·'조사에서 확인된 사실' 표현. 결론으로 인정할지 확인 (DOC-072도 '가설을 확인했다')", ["D1"]),
 ("G009", "DOC-077"): ("C", "CAPA 문서가 조사 결론을 '인용'한 것 — 직접 답으로 볼지 보조로 볼지", ["D1", "D10"]),
 ("G010", "DOC-106"): ("B", "DOC-071과의 기록 충돌 해소 전에는 확정 불가. PDF 표기 상태 '합성 예시'와 DB 상태 APPROVED 불일치도 확인", ["D4", "D8"]),
 ("G011", "DOC-021"): ("A", "HN 지정 의도 확인. 원문 'CoA의 적합 결과는 … 변경 승인 전체를 대체하지 않는다'", ["D1"]),
 ("G011", "DOC-104"): ("A", "없음 (Master 제조기록서, 질문과 거의 같은 문장)", ["D8"]),
 ("G012", "DOC-077"): ("C", "질문의 'CAPA'가 DEV-2507-03-CAPA(DOC-073)만 뜻하는지 — G013 판단과 연동. G028에서는 Relevant", ["D1", "D6"]),
 ("G013", "DOC-071"): ("B", "G013 처리 방식(제외 / 기대 답변 명시)이 정해진 뒤 결정", ["D6", "D1"]),
 ("G021", "DOC-021"): ("C", "'어떻게 확인했어'에 계획된 통제(위험평가 표)를 포함할지 — 실제 수행 기록 아님", ["D8", "D10"]),
 ("G021", "DOC-077"): ("A", "사건 후 재대조 기록을 '공급자 변경 시 확인'으로 볼지만 확인", ["D8"]),
 ("G022", "DOC-006"): ("B", "질문 전제 오류. 문구를 사건 기준으로 고치면 불필요, 그대로 두면 유일한 문자 일치 문서", ["D5", "D8"]),
 ("G022", "DOC-077"): ("B", "질문 문구 결정(D5) 후 확정. 사건 기준으로 고치면 A 수준", ["D5", "D1"]),
 ("G023", "DOC-022"): ("B", "'최신' 표현 처리(D2)와 함께 결정. 근거 수준은 DOC-021과 같음", ["D2", "D1"]),
 ("G023", "DOC-094"): ("B", "이전 '유지' 결정을 바꾸는 항목. 규격 원문이 코퍼스에 없음 — 문서 담당자 확인", ["D2"]),
 ("G024", "DOC-022"): ("A", "없음 (P-01/L-2507 경계와 '다른 제품과 Lot에 자동 확대하지 않는다' 직접 명시)", ["D3", "D8"]),
 ("G024", "DOC-100"): ("A", "Neutral과 Unlabeled 중 선택 (근거 문장 없음은 명확)", ["D3"]),
 ("G025", "DOC-021"): ("A", "없음 (CHG-2507 기록서 자체의 판단 기준)", ["D8"]),
}
assert set(K) == {(r["query_id"], r["doc"]) for r in CH}
LBL = {"Relevant": "relevant", "Hard Negative": "hard_negative", "Neutral": "neutral", "Unlabeled": "unlabeled"}
items = []
for i, r in enumerate(sorted(CH, key=lambda r: (r["query_id"], r["doc"])), 1):
    c, chk, dec = K[(r["query_id"], r["doc"])]
    items.append({"change_id": f"C{i:02d}", "query_id": r["query_id"], "query": r["query"], "doc": r["doc"],
                  "current_label": r["current_label"], "proposed_label": r["scenario_label"], "class": c,
                  "pdf_file": r["pdf_file"], "pages": r["pages"], "evidence": r["evidence"], "evidence_kind": r["evidence_kind"],
                  "reason": r["reason"], "scope_fit": r["scope_fit"], "pre_approval_check": chk, "decisions": dec,
                  "priority_question": r["query_id"] in {"G007", "G010", "G013", "G022", "G023"}})
cnt = {k: sum(1 for x in items if x["class"] == k) for k in "ABC"}

DEC_TITLE = {d["id"]: d["title"] for d in PR["decisions"]}
dec_map = {d: [x["change_id"] for x in items if d in x["decisions"]] for d in DEC_TITLE}

PRIORITY = {
 "G007": {"issue": "'현재까지'의 의미가 불명확", "evidence": ["DOC-056 p1: 결과는 8주 시점까지의 초기 경향만 설명하며 … 보고서 승인일 2025-10-01",
          "DOC-064 p1: 16주까지의 진행 상태를 요약 / 효력일 메타데이터 2025-12-01",
          "DOC-060 p2: 최종 질문에는 승인된 STB-0107 및 최신 STB-0112 상태를 확인해야 한다"],
          "options": ["(a) 질문 유지 + DOC-064 Relevant 추가", "(b) 질문 유지, Gold는 DOC-056만 (STB-0107 보고서로 해석)",
                      "(c) 분리 — G007a 'STB-0107 안정성 보고서의 결론과 승인일은?'(056) / G007b '가장 최근 안정성 요약은 몇 주까지이고 효력일은?'(064)"],
          "ask": "질문 작성자: 의도한 정답이 STB-0107 보고서인가, 최신 요약인가?", "changes": ["G007 DOC-064"]},
 "G010": {"issue": "기록 간 범위 충돌 (투입 없음 vs 칭량 기록)", "evidence": [
          "DOC-071 p1: 확인된 불일치는 6개 용기 중 1개 용기의 내부 전사 라벨 … / p2: 6개 용기 전량 … 격리 … 불출·계량·제조 투입 기록 없음",
          "DOC-091 p2 (기준일 2025-08-06): 자재 RM-17 / L-2507 12.498 kg CoA·불출·칭량 대조",
          "DOC-106 p2 (PDF 상태란 '합성 예시', 기준일 2025-08-12, DB 상태 APPROVED): 불출 RM-17 / L-2507 … 실제량 12.498 kg",
          "DOC-098 p2: 2025-08-12 불출·사용 상태 예시 P-01/L-2507 MBR·QA 해제 기록 확인"],
          "options": ["(a) 검수 답변에 맞춰 Gold 확정 (071·091 + 106)", "(b) G010a '격리 용기 투입 여부' / G010b 'L-2507 RM-17 칭량 기록'으로 분리",
                      "(c) 합성 문서 수정(유수환 결정)이 있으면 그 이후 재검증"],
          "ask": "유수환 확인 질문 Q1~Q5 (아래)", "changes": ["G010 DOC-106"]},
 "G013": {"issue": "원문으로 답을 확정할 수 없음", "evidence": [
          "DOC-073 p1: DEV-2507-03-CAPA는 … 불일치 사건의 후속 조치 기록이다 (기준일 2025-09-01). 본문에 CAPA-2507-01 언급 없음",
          "DOC-077 p1: 문서번호 CAPA-2507-01 v1.0. 연계 Deviation DEV-2507-03 (효력 2025-09-10). 본문에 DEV-2507-03-CAPA 언급 없음",
          "DOC-071 p4: CAPA-2507-01 반복 방지를 위한 공급자·입고 식별 CAPA"],
          "options": ["(a) 유지 + 기대 답변 '두 기록의 관계는 원문에 없음. 문서번호·승인일이 다른 별개 문서로 등록됨'을 명시",
                      "(b) Dev 평가에서 제외(사유 기록)", "(c) 합성 문서 담당자가 관계를 정해 문서에 반영한 뒤 재검증"],
          "ask": "유수환(합성 문서 검수): 두 CAPA를 같은 건으로 설계했는가, 별개로 설계했는가?", "changes": ["G013 DOC-071", "G012 DOC-077(연동)"]},
 "G022": {"issue": "질문 전제가 원문 사건과 다름", "evidence": [
          "DOC-071 p1: 6개 용기 중 1개 용기의 내부 전사 라벨에 기재된 공급자 Lot S250806-10과 외부 원라벨·출하자료의 S250806-01 간 불일치",
          "DOC-072 p1: 외부 공급업체 라벨의 RM-17 표기와 내부 자재 식별 라벨의 코드가 일치하지 않는 점이 발견됐다",
          "DOC-006 p1 (SOP 예시): 공급업체 라벨 양식의 내부 코드 누락과 입고 단계 식별통제를 개선한다"],
          "options": ["(a) 수정안 1 채택 → Gold 071·072·077, DOC-006 불필요",
                      "(b) 수정안 2 채택 (절차 질문으로 바꿈) → Gold 006 (+073 검토)",
                      "(c) 원문 유지 → DOC-006 추가(신뢰도 하), 077은 검토"],
          "rewrites": [
           "수정안 1 (사건 기준, 권고): \"RM-17 입고 때 내부 전사 라벨의 공급자 Lot 코드가 외부 원라벨과 달랐을 때 어떤 조치를 했어?\"",
           "수정안 1-b (식별자 포함): \"DEV-2507-03에서 내부 라벨과 외부 원라벨의 Lot 코드 불일치를 발견한 뒤 어떤 조치를 했어?\"",
           "수정안 2 (절차 기준): \"공급업체 라벨 양식에 내부 코드가 빠져 있으면 CAPA로 어떤 조치를 하도록 되어 있어?\""],
          "ask": "질문 작성자: 의도한 상황이 '코드 불일치'인가 '코드 누락'인가?", "changes": ["G022 DOC-006", "G022 DOC-077"]},
 "G023": {"issue": "'최신' 표현과 규격 원문 부재, DOC-094 근거 없음", "evidence": [
          "DOC-021 p2: 본 변경은 원자재 RM-17의 공급처 전환 및 RM17-SPEC v2.0 적용을 포함한다",
          "DOC-027 p1: 본 비교표는 RM17-SPEC v1.4와 v2.0의 조항·시험항목·단위·수용기준 차이를 추적하여",
          "DOC-022 p1 (HN): SUP-01에서 SUP-02로 공급처를 바꾸고 RM17-SPEC v1.4를 v2.0으로 개정하는 변경",
          "DOC-094: 4쪽 전체에 'RM17-SPEC' 없음. 코퍼스에 RM17-SPEC 규격서 문서 없음, '최신' 표현 없음"],
          "options": ["(a) 질문 유지 + Gold 021·027(+022), 094 Neutral",
                      "(b) 질문 수정안 \"CHG-2507로 적용하기로 한 RM17-SPEC 규격 버전은?\" (제안만)",
                      "(c) 094 유지(이전 결정 유지) — 근거 없음을 overlay 메모로 기록"],
          "ask": "유수환(합성 문서): RM17-SPEC 규격서 원본을 코퍼스에 넣을 계획이 있는가? DOC-094에 규격 버전을 표기하려던 의도였는가?", "changes": ["G023 DOC-022", "G023 DOC-094"]},
}
YOO_Q = [
 "Q1. DOC-071은 2025-08-06 입고분 '6개 용기 전량'을 격리하고 '불출·계량·제조 투입 기록 없음'이라고 적었습니다. 같은 날짜(기준일 2025-08-06)의 DOC-091 MBR에는 RM-17 / L-2507 12.498 kg 칭량이 있습니다. 12.498 kg은 어느 용기(또는 어느 입고분)에서 나온 자재로 설계했나요?",
 "Q2. DOC-106(RM-17 칭량·불출 기록, 기준일 2025-08-12)의 12.498 kg은 DOC-091과 같은 칭량 건인가요? 격리 해제(QA 해제) 이후의 불출로 설계했나요? DOC-098 p2에는 '2025-08-12 불출·사용 상태 예시 … MBR·QA 해제 기록 확인'이라고 되어 있습니다.",
 "Q3. DOC-077 p2의 'SUP-02 연속 3개 입고 Lot … 2025-08-12, 08-26, 09-09 입고기록'의 2025-08-12 입고분과 DOC-106의 2025-08-12 불출은 관계가 있나요?",
 "Q4. DOC-106 PDF 상태란은 '합성 예시'인데 문서 목록/DB의 승인 상태는 APPROVED입니다. 어느 쪽이 의도된 상태인가요?",
 "Q5. G010 '해당 원자재가 제조에 투입됐는지'의 의도된 답은 (a) 투입 안 됨(격리 자재), (b) 투입됨(L-2507 칭량 기록), (c) 격리 자재는 미투입이고 다른 용기/입고분은 투입 중 무엇인가요? 문서를 고칠 계획이 있다면 알려 주세요.",
]
TEAM = [
 ("유수환 (합성 문서 최종 검수)", ["G010 Q1~Q5", "G013 두 CAPA 기록의 설계 의도", "G023 RM17-SPEC 규격서 부재와 DOC-094 규격 버전 표기 의도",
                                   "G022·G007 질문 원 작성 의도(질문 작성자가 다르면 그 사람에게)"]),
 ("신예림 (적격성 라벨·Gold 동결 공동 결정)", ["xlsx Gold Set 반영 여부와 ADR 기록 (ownership.md §142: 시험셋 변경은 두 사람 동의)",
                                              "Hard Negative 8건 → Relevant: Hard Negative가 적격성(오답 함정) 시나리오와 연결돼 있는지 확인 (예: DOC-023, DOC-071, DOC-077)",
                                              "Relevant → Neutral (DOC-094, DOC-100)이 Rule Engine·Release Gate 시나리오에 쓰이는지 여부"]),
 ("최윤지 (본인, 관련성 라벨 담당)", ["A 13건 승인 여부", "C 6건 라벨 판단(D9·D10 정책)", "B 7건은 위 확인 후 결정"]),
]

SCHEMA = {
 "version": "dev24-overlay-v2",
 "status": "DRAFT | ACTIVE",
 "base": {"overlay_v1_file": "gold-overlay.json", "overlay_v1_sha256": "<v1 sha256>", "gold_workbook_sha256": "<xlsx sha256>",
          "audit_sha256": "<gold-audit-dev24.json sha256>", "proposal_sha256": "<gold-change-proposal-dev24.json sha256>"},
 "inherit_v1": True,
 "label_changes": [
  {"change_id": "C02", "query_id": "G001", "doc": "DOC-023", "from": "hard_negative", "to": "relevant", "decisions": ["D1"],
   "evidence": {"pdf_file": "DOC-023_CHG-2507-APP_변경 승인 기록.pdf", "page": 1, "quote": "변경 승인 범위는 RM-17 공급처 SUP-01→SUP-02 및 규격 RM17-SPEC v1.4→v2.0"},
   "status": "APPROVED", "approved_by": "최윤지", "approved_at": "YYYY-MM-DD", "note": ""},
  {"change_id": "C25", "query_id": "G024", "doc": "DOC-100", "from": "relevant", "to": "neutral", "decisions": ["D3"],
   "evidence": {"pdf_file": "DOC-100_RECON-2507.pdf", "page": 1, "quote": "인덱스는 원본 승인이나 완전성 평가가 아니다"},
   "status": "PENDING", "approved_by": None, "approved_at": None, "note": "PENDING/REJECTED 항목은 적용되지 않음"}],
 "question_changes": [
  {"query_id": "G022", "action": "replace_with", "new_query_id": "G022a", "text": "<승인된 문구>", "relevant": ["DOC-071", "DOC-072"],
   "status": "PENDING", "approved_by": None, "approved_at": None}],
 "excluded_queries_add": [{"query_id": "G013", "reason": "<사유>", "status": "PENDING"}],
}
RULES = [
 "v1 파일(gold-overlay.json, SHA-256 a4bc62f4…e165)은 수정하지 않는다. v2는 새 파일 gold-overlay-v2.json으로 만들고, `base`에 v1·xlsx·감사·제안 파일의 SHA-256을 기록한다. 로더는 해시가 다르면 중단한다.",
 "유효 라벨 계산 순서: (1) xlsx Gold Set(dev) → (2) v1 overlay(제외·relevant_overrides·neutral) → (3) v2 `label_changes` 중 status=APPROVED만 적용.",
 "각 변경의 `from`은 (2)까지의 유효 라벨과 같아야 한다. 다르면 오류로 중단한다(예: 이미 바뀐 라벨을 다시 바꾸는 실수 방지).",
 "한 문서는 한 질문 안에서 relevant / hard_negative / neutral / unlabeled 중 하나만 갖는다. hard_negative→relevant는 HN 집합에서 빼고 relevant에 넣으며, relevant→neutral은 relevant에서 빼고 neutral에 넣는다.",
 "neutral은 채점 전에 순위에서 제거한다(v1과 같은 규칙). unlabeled로 바꾸면 순위에 남지만 정답도 HN도 아니다.",
 "질문 변경은 원 ID를 덮어쓰지 않는다. 새 ID(G022a 등)를 추가하고 원 질문은 `excluded_queries_add`에 사유와 함께 둔다. Holdout ID(G031~G048)가 나오면 로더가 오류로 중단한다.",
 "status는 PENDING / APPROVED / REJECTED. 승인자·승인일·결정 ID(D1~D11)를 필수로 둔다. v2를 확정(ACTIVE)하면 이후 라벨 변경은 v3로 한다.",
 "평가 결과는 새 이름(*-dev24v2-*.json)으로 저장하고, 기존 Dev24 결과(x4a-dev24-*, x8b/x8c/x9/x10-*)는 덮어쓰지 않는다. v1·v2 지표를 나란히 보고한다.",
 "v2를 읽는 로더·채점 코드는 아직 없다. 승인 후 별도 작업으로 실험 코드(ai/ 아래, Git 미추적)에 추가한다. 서비스 코드는 바꾸지 않는다.",
]

paths = {k: OUT / f"gold-v2-review-dev24.{k}" for k in ("md", "csv", "json")}
for p in paths.values():
    if p.exists(): raise SystemExit(f"{p.name} exists; refusing to overwrite")
src_sha = hashlib.sha256((OUT / "gold-change-proposal-dev24.json").read_bytes()).hexdigest()
paths["json"].write_text(json.dumps({"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    "status": "REVIEW PACK — 승인·적용 없음", "proposal_sha256": src_sha, "class_definitions": {
     "A": "APPROVAL_READY", "B": "TEAM_REVIEW_REQUIRED", "C": "LABEL_REVIEW_REQUIRED"},
    "counts": cnt, "items": items, "decision_links": dec_map, "priority_questions": PRIORITY,
    "questions_for_yoo": YOO_Q, "team_checks": TEAM, "overlay_v2_schema_example": SCHEMA, "overlay_v2_rules": RULES},
    ensure_ascii=False, indent=1), encoding="utf-8")
cols = ["change_id", "query_id", "query", "doc", "current_label", "proposed_label", "class", "pdf_file", "pages", "evidence",
        "evidence_kind", "reason", "scope_fit", "pre_approval_check", "decisions", "priority_question"]
with open(paths["csv"], "w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=cols + ["approve(Y/N/HOLD)", "approver", "approved_at", "memo"]); w.writeheader()
    for x in items: w.writerow({**{k: (",".join(x[k]) if k == "decisions" else x[k]) for k in cols}, "approve(Y/N/HOLD)": "", "approver": "", "approved_at": "", "memo": ""})

br = lambda s: s.replace(" | ", "<br>")
L = ["# Dev24 Gold v2 최종 검토표 (승인 전)", "", f"담당: 최윤지 · {datetime.now(timezone.utc).date()} · SIMULATION / NOT FOR REGULATORY USE", "",
     "> 승인·적용한 라벨은 없습니다. Gold·overlay·질문·평가 결과는 그대로입니다. 질문 수정안은 제안일 뿐입니다.",
     f"> 원본: `gold-change-proposal-dev24.json` (SHA-256 `{src_sha[:12]}…`). 승인 기록용 빈 칸이 있는 CSV: `gold-v2-review-dev24.csv`.", "",
     "## 1. 분류 결과", "",
     f"- **A. APPROVAL_READY {cnt['A']}건** — 직접 근거, 범위 일치, 문서 역할 적절, 모순 없음",
     f"- **B. TEAM_REVIEW_REQUIRED {cnt['B']}건** — 질문 전제·문서 간 모순·최신/범위 불명확·문서 담당자 확인 필요",
     f"- **C. LABEL_REVIEW_REQUIRED {cnt['C']}건** — 직접/보조 구분, HN→Relevant 근거 정도, Neutral/Relevant 판단 필요", "",
     "| 분류 | 변경 |", "|---|---|"]
for k in "ABC":
    L.append(f"| {k} | " + ", ".join(f"{x['change_id']} {x['query_id']} {x['doc'].replace('DOC-','')}" for x in items if x["class"] == k) + " |")
L += ["", "## 2. 승인표 (26건)", "",
      "| ID | G-ID | 문서 | 현재 → 제안 | 분류 | PDF · 쪽 | 직접 근거 문장 | 변경 근거 | 승인 전 확인 | 결정 |", "|---|---|---|---|---|---|---|---|---|---|"]
for x in items:
    L.append(f"| {x['change_id']} | {x['query_id']}{' ★' if x['priority_question'] else ''} | {x['doc']} | {x['current_label']} → **{x['proposed_label']}** | {x['class']} | {x['pdf_file']} · p{x['pages']} | {br(x['evidence'])} | {x['reason']} | {x['pre_approval_check']} | {', '.join(x['decisions'])} |")
L += ["", "★ = 우선 검토 질문. 질문 원문·범위 적합성(제품/Lot/변경/버전/상태)은 CSV `query`·`scope_fit` 열.", "",
      "## 3. 결정(D1~D11) ↔ 변경 연결", "", "| 결정 | 내용 | 연결된 변경 |", "|---|---|---|"]
for d, t in DEC_TITLE.items():
    L.append(f"| {d} | {t} | {', '.join(dec_map[d]) or '변경 없음 (정책·적용 위치 결정)'} |")
L += ["", "## 4. 우선 검토 질문", ""]
for q, p in PRIORITY.items():
    L += [f"### {q} — {p['issue']}", "", f"질문: {next(x['query'] for x in PR['rows'] if x['query_id']==q)}", "", "근거:"]
    L += [f"- {e}" for e in p["evidence"]]
    if "rewrites" in p:
        L += ["", "질문 수정안 (제안만, 적용 안 함):"] + [f"- {r}" for r in p["rewrites"]]
    L += ["", "선택지:"] + [f"- {o}" for o in p["options"]] + ["", f"확인 대상: {p['ask']} · 관련 변경: {', '.join(p['changes'])}", ""]
L += ["### G010 — 유수환에게 보낼 확인 질문", ""] + [f"{q}" for q in YOO_Q] + [""]
L += ["## 5. 팀원 확인 사항", ""]
for who, xs in TEAM:
    L += [f"**{who}**"] + [f"- {x}" for x in xs] + [""]
L += ["## 6. Gold v2 적용 계획 (overlay v2 구조 제안)", "", "적용 규칙:"] + [f"{i}. {r}" for i, r in enumerate(RULES, 1)]
L += ["", "구조 예시 (값은 예시, 승인 상태 아님):", "", "```json", json.dumps(SCHEMA, ensure_ascii=False, indent=1), "```", "",
      "## 한계", "", "- A/B/C 분류와 확인 사항은 검토자 판단입니다. 근거 문장은 이전 감사에서 PDF 파싱 텍스트와 일치함을 확인했습니다.",
      "- overlay v2 로더·채점 코드는 만들지 않았습니다(승인 후 작업)."]
paths["md"].write_text("\n".join(L) + "\n", encoding="utf-8")
print(cnt); print({d: v for d, v in dec_map.items()})
