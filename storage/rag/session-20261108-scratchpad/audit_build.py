"""Dev24 Gold audit — build outputs from manual PDF verdicts. Every evidence quote is checked verbatim
against the parsed PDF page text (whitespace-normalised). Read-only w.r.t. Gold/overlay; refuses to overwrite."""
import csv, hashlib, json, re, sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"C:\Users\CHOIYJ\Desktop\auditflow-ai")
S = Path(__file__).parent
OUT = ROOT / "storage" / "rag" / "dev24"
P = json.load(open(S / "x7-pages.json", encoding="utf-8"))
SCAN = json.load(open(S / "gold-audit-scan.json", encoding="utf-8"))
FILES = {}  # filled from scan metadata below via doc number
norm = lambda t: re.sub(r"\s+", " ", t)
PAGE = {d: {p["page"]: norm(p["text"]) for p in pages} for d, pages in P.items()}

# ---------------------------------------------------------------- verdicts (manual reading of PDF text)
# per gold doc: (doc, verdict, role, [(page, quote)], scope_match, confusion_note, note)
G = {
"G001": [("DOC-021", "CONFIRMED", "직접", [(2, "규격 문서 RM17-SPEC v1.4 RM17-SPEC v2.0"), (1, "RM-17의 공급처를 기존 공급업체 SUP-01에서 대체 공급업체 SUP-02로 변경하고, 개정 규격 RM17-SPEC v2.0")],
          "CHG-2507/P-01/L-2507 일치", "DOC-022·023·045도 같은 전후 정보를 담음", "")],
"G002": [("DOC-021", "CONFIRMED", "직접", [(1, "변경 승인일 2025-07-18 적용 가능일 2025-08-04")], "일치", "", ""),
         ("DOC-023", "CONFIRMED", "직접", [(1, "2025-07-18 변경 추진 승인, 2025-07-20 VP-0412 사전 승인"), (3, "18 변경 추진 승인, 2025-07-20 Validation 계획 승인, 2025-07-31 실행 종료, 2025-08-01 결과 승인")], "일치", "", "")],
"G003": [("DOC-037", "CONFIRMED", "직접", [(2, "함량 98.0–102.0 % 각 시료 개별값"), (2, "3개 독립 채취 시료")], "VP-0412/CHG-2507/L-2507 일치",
          "DOC-036(VR-0412)에도 같은 기준이 결과와 함께 있음(HN 지정)", "표 추출 순서상 '3개 독립 채취 시료'는 외관·식별 행 칸에 위치. 함량 행은 '각 시료 개별값'. 시료 수 3개는 DOC-036 p1 '세 측정 단위'와 일치")],
"G004": [("DOC-036", "CONFIRMED", "직접", [(2, "함량 98.0–102.0 % 99.2 / 100.1 / 99.6 % 적합")], "L-2507 일치", "DOC-042(VR-0420)에 동일 반복값·판정", "")],
"G005": [("DOC-058", "CONFIRMED", "직접", [(2, "장기 0주 LT-2507-T00 6.2 100.1 / 1.4"), (2, "장기 2주 LT-2507-T02 6.2 99.9 / 1.5 장기 4주 LT-2507-T04 6.3 99.7 / 1.6 장기 8주 LT-2507-T08 6.3 99.4 / 1.7")], "CHG-2507/L-2507 일치", "", "0·2·4·8주 네 시점이 모두 있는 문서는 DOC-058뿐"),
         ("DOC-057", "SUPPORTING", "보조", [(2, "시점 0·2·4·8주 + 12·16주 연장"), (1, "본문은 실행 전 승인 계획이며 결과 보고서가 아니다")], "일치", "", "계획서: 시점·기준만 있고 함량값 없음. 질문(값 표)의 직접 근거 아님")],
"G007": [("DOC-056", "CONFIRMED", "직접", [(1, "결과는 8주 시점까지의 초기 경향만 설명하며 유효기간 설정이나 장기 안정성을 확정하지 않는다"), (1, "보고서 승인일 2025-10-01")], "P-01/L-2507/CHG-2507, 승인", "DOC-064(STB-0112, 16주 최신 요약)", "'현재까지'를 최신 요약으로 해석하면 DOC-064도 필요")],
"G008": [("DOC-071", "CONFIRMED", "직접", [(1, "2025-08-06 RM-17 입고 확인 중 공급자 외부 라벨과 내부 식별정보 간 Lot 코드 불일치를 발견했다")], "L-2507 일치", "DOC-072(HN)도 같은 발견 사실을 서술", "")],
"G009": [("DOC-072", "CONFIRMED", "직접", [(3, "4.2 원인 판정"), (3, "내부 식별 코드 전사 과정에서 한 자리 문자가 달랐다는 가설을 확인했다")], "CHG-2507 일치",
          "DOC-071(HN) p2·DOC-077(HN) p1도 원인을 서술", "원문 표현은 '가설을 확인했다'(확정 원인 표현과 차이)")],
"G010": [("DOC-071", "CONFIRMED", "직접", [(2, "불출·계량·제조 투입 기록 없음"), (2, "검색된 불출·제조 기록에서 P-01 투입은 확인되지 않아")], "P-01/L-2507 일치", "", "격리 자재 기준 '투입 없음'"),
         ("DOC-091", "CONFIRMED", "직접", [(2, "자재 RM-17 / L-2507 12.498 kg CoA·불출·칭량 대조")], "P-01/L-2507 일치", "DOC-092(L-2508) 혼동 위험",
          "DOC-071의 '투입 기록 없음'과 DOC-091·106의 RM-17/L-2507 12.498 kg 칭량 기록 사이 범위(격리 용기 vs Lot 전체) 관계가 원문에 명시되지 않음 → 사용자 검토")],
"G011": [("DOC-023", "SUPPORTING", "보조", [(3, "승인과 실행은 동일 사건이 아니며")], "CHG-2507 일치", "", "CoA와 승인의 관계를 직접 말하는 문장 없음. 변경 승인 단계 근거로만 보조"),
         ("DOC-091", "SUPPORTING", "보조", [(1, "변경 CHG-2507의 적용 가능일과 QA 자재 상태가 확인된 뒤 제조가 시작된 것으로 설정한다")], "일치", "", "투입은 QA 자재 상태 확인 후라는 보조 근거. CoA 언급은 '대조' 항목뿐"),
         ("DOC-094", "CONFIRMED", "직접", [(1, "공급자 시험 결과의 적합과 사내 QA 입고·사용 승인을 구분한다"), (3, "CoA 적합은 공급자 결과의 해석이며")], "일치", "", "")],
"G012": [("DOC-006", "SUPPORTING", "보조", [(1, "변경 후 연속 3개 Lot의 라벨·CoA·내부 코드 대조, 불일치 0건 및 확인기록 완결을 효과성 기준 예시로 사용한다")], "SOP(제품·Lot·변경 메타데이터 없음)", "", "절차서 예시 기준. '확인했어'(실제 수행)의 직접 근거는 CAPA 기록"),
         ("DOC-073", "CONFIRMED", "직접", [(2, "효과성은 후속 3개 RM-17 입고 Lot에 대한 라벨 대조 기록 완전성 및 불일치 발생 시 격리·QA 통보 적시성")], "CHG-2507 일치", "DOC-077(HN)에 더 구체적인 기준·결과", "")],
"G013": [("DOC-073", "CONFIRMED", "직접(식별)", [(1, "문서 ID / 문서번호 DOC-073 / DEV-2507-03-CAPA"), (1, "DEV-2507-03-CAPA는 RM-17 L-2507 외부 라벨과 내부 식별 코드 불일치 사건의 후속 조치 기록이다")], "CHG-2507 일치", "", "두 기록의 관계(동일/별개)를 직접 말하는 문장은 어느 PDF에도 없음. 문서번호·승인일(2025-09-01 vs 2025-09-10) 차이만 확인 가능"),
         ("DOC-077", "CONFIRMED", "직접(식별)", [(1, "문서번호 CAPA-2507-01 v1.0. 연계 Deviation DEV-2507-03"), (1, "효력 시작일 2025-09-10")], "CHG-2507 일치", "", "위와 같음. DOC-073 본문에 CAPA-2507-01 언급 없음")],
"G014": [("DOC-022", "CONFIRMED", "직접", [(3, "검토 자료는 RM17-SPEC v1.4/v2.0 비교표, SUP-02 공급자 자료, CoA 예시, 제품 P-01 제조 흐름, L-2507")], "P-01 일치", "DOC-026(CHG-2411 영향평가) 혼동 위험", "")],
"G015": [("DOC-021", "SUPPORTING", "보조(부분)", [(1, "변경 승인일 2025-07-18 적용 가능일 2025-08-04")], "일치", "", "네 사건 중 2개(QA 승인, 적용 가능일)"),
         ("DOC-023", "CONFIRMED", "직접", [(3, "18 변경 추진 승인, 2025-07-20 Validation 계획 승인, 2025-07-31 실행 종료, 2025-08-01 결과 승인")], "일치", "", "네 사건 순서를 한 문서에 모두 기록"),
         ("DOC-036", "SUPPORTING", "보조(부분)", [(1, "프로토콜 VP-0412 v1.0 사전 승인일 2025-07-20"), (1, "효력 시작일 2025-08-01")], "일치", "", "계획 승인·결과 승인 2개"),
         ("DOC-037", "SUPPORTING", "보조(부분)", [(1, "프로토콜 승인일 2025-07-20")], "일치", "", "계획 승인 1개")],
"G016": [("DOC-094", "CONFIRMED", "직접", [(1, "문서 ID / 번호 DOC-094 / RM-17-COA-2507")], "P-01/L-2507 일치", "DOC-095(RM-17-COA-2508) 혼동 위험", "")],
"G021": [("DOC-071", "CONFIRMED", "직접", [(2, "대조 외부 원라벨, 공급자 CoA"), (2, "6개 외부 원라벨과 수량·포장 표기 대조, 전 용기 확인")], "CHG-2507/P-01 일치", "", ""),
         ("DOC-072", "CONFIRMED", "직접", [(2, "공급업체 원본 라벨과 CoA, 입고 로그를 대조")], "일치", "", ""),
         ("DOC-094", "SUPPORTING", "보조", [(3, "성적서 원본번호, 공급자 Lot, 검체 정보, 시험법·규격 개정 버전 및 승인 상태를 검토한다")], "일치", "", "CoA 자체의 검토 항목. 라벨 정보 확인 내용은 없음")],
"G022": [("DOC-071", "CONFIRMED", "직접", [(2, "해당 RM-17은 QA 적합 판정 전 창고 보류"), (2, "2인 확인으로 내부 라벨 정정 기록")], "L-2507 일치", "", "전제 차이: 원문 사건은 내부 전사 라벨의 Lot 코드 '불일치'이며 '외부 라벨에 내부 코드가 안 보임'이 아님"),
         ("DOC-072", "CONFIRMED", "직접", [(2, "수령 담당자는 미사용 자재를 보류 구역으로 이동했고 QA는 L-2507 수령 단위와 출고 상태를 확인했다")], "L-2507 일치", "", "전제 차이 동일")],
"G023": [("DOC-021", "CONFIRMED", "직접", [(2, "본 변경은 원자재 RM-17의 공급처 전환 및 RM17-SPEC v2.0 적용을 포함한다")], "CHG-2507 일치", "", "'최신'이라는 표현은 어느 PDF에도 없음. v2.0이 개정본이라는 사실로 추론"),
         ("DOC-027", "CONFIRMED", "직접", [(1, "본 비교표는 RM17-SPEC v1.4와 v2.0의 조항·시험항목·단위·수용기준 차이를 추적하여")], "CHG-2507 일치", "", ""),
         ("DOC-094", "SUSPECT", "근거 없음", [(1, "품목 규격 버전, 시험법 버전, 공급자 서명과 검토 시점을 함께 확인하도록 구성했으며")], "CHG-2507 일치", "", "4쪽 전체에 'RM17-SPEC'·규격 버전 값 없음(사용자가 이전에 유지 결정)")],
"G024": [("DOC-021", "CONFIRMED", "직접", [(2, "변경 승인 범위에 명시되지 않은 제품, Lot, 제조소 또는 규격 개정은 본 승인으로 간주하지 않는다")], "CHG-2507 일치", "", ""),
         ("DOC-023", "CONFIRMED", "직접", [(1, "이 기록은 다른 제품이나 Lot에 대한 포괄 승인으로 해석하지 않는다")], "일치", "", ""),
         ("DOC-100", "SUSPECT", "참조 목록", [(1, "인덱스는 원본 승인이나 완전성 평가가 아니다"), (2, "변경관리 DOC-021/023 범위·승인·적용 원본 확인 필요")], "CHG-2507, Lot 공통", "", "다른 제품·Lot 적용 여부에 대한 문장 없음. DOC-021/023을 가리키는 상호참조 인덱스")],
"G025": [("DOC-003", "CONFIRMED", "직접", [(3, "평균값으로 개별 부적합을 상쇄하지 않는다")], "SOP(VP-0412 예시 포함)", "", ""),
         ("DOC-007", "CONFIRMED", "직접", [(3, "실제 결과가 허용범위를 벗어나면 평균으로 상쇄하지 않고 해당 결과를 보존해")], "SOP", "", "제조기록서 절차 맥락"),
         ("DOC-037", "CONFIRMED", "직접", [(2, "개별 부적합을 평균으로 상쇄")], "CHG-2507 일치", "", "표 추출상 '금지'가 다음 칸에 위치('… 각 시료 개별값 금지')")],
"G027": [("DOC-072", "CONFIRMED", "직접", [(2, "CAPA 필요성과 종결은 별도 판단"), (4, "별도 승인된 CAPA 또는 변경관리로 이관하되 자동 연계하지 않음")], "CHG-2507 일치", "", ""),
         ("DOC-073", "CONFIRMED", "직접", [(1, "사건 사실·격리·원인 조사와 CAPA 실 행/효과성 검토를 구분한다")], "일치", "", ""),
         ("DOC-077", "SUPPORTING", "보조", [(2, "2025-09-10 효과성 적합 및 CAPA 종결을 승인한 것으로 구성했다")], "일치", "", "CAPA 완료(종결) 기록 자체. 조사와 분리된다는 문장은 없음")],
"G028": [("DOC-006", "CONFIRMED", "직접", [(4, "효과성 실패, 문제 재발 또는 자료 부족 시 CAPA를 종결하지 않는다"), (3, "입고 통제는 실제 Lot별 확인기록으로 확인한다")], "SOP", "", ""),
         ("DOC-073", "CONFIRMED", "직접", [(2, "완료일만 입력된 조치는 효과 확인 완료로 보지 않는다"), (2, "효과성은 후속 3개 RM-17 입고 Lot")], "CHG-2507 일치", "DOC-102·103(다른 CAPA의 '3개' 기준) 혼동 위험", ""),
         ("DOC-077", "CONFIRMED", "직접", [(2, "효과성 기준은 (1) SUP-02 연속 3개 입고 Lot에서 공급자 Lot·자재 코드·내부 Lot 간 불일치 0건")], "CHG-2507 일치", "", "")],
"G029": [("DOC-036", "CONFIRMED", "직접", [(2, "함량 98.0–102.0 % 99.2 / 100.1 / 99.6 % 적합")], "CHG-2507/L-2507 일치", "DOC-094(CoA 함량 99.6%) 혼동 위험(HN)", ""),
         ("DOC-042", "CONFIRMED", "직접", [(2, "함량 반복값 99.2, 100.1, 99.6 % 98.0–102.0 % 적합")], "일치", "", "")],
"G030": [("DOC-058", "CONFIRMED", "직접", [(2, "장기 4주 LT-2507-T04 6.3 99.7 / 1.6")], "L-2507 일치", "", "LT-2507-T04가 나오는 유일한 PDF")],
}
# missing candidates: (q, doc, strength, [(page, quote)], current_label, reason)
#   strength: DIRECT (질문에 직접 답함) / PARTIAL (일부 답) / SUPPORTING (보조)
M = [
("G001", "DOC-022", "DIRECT", [(1, "SUP-01에서 SUP-02로 공급처를 바꾸고 RM17-SPEC v1.4를 v2.0으로 개정하는 변경")], "", "같은 CHG-2507 영향평가에 전후 공급처·규격 버전 명시"),
("G001", "DOC-023", "DIRECT", [(1, "변경 승인 범위는 RM-17 공급처 SUP-01→SUP-02 및 규격 RM17-SPEC v1.4→v2.0")], "HN", "Hard Negative로 지정됐으나 질문 답을 그대로 포함 (HN 충돌)"),
("G001", "DOC-045", "DIRECT", [(2, "공급처 SUP-01 SUP-02 제조소·공정 정보 검토 규격 RM17-SPEC v1.4 RM17-SPEC v2.0")], "", "VR-0423 변경 전후 비교표"),
("G002", "DOC-022", "DIRECT", [(3, "변경 승인 2025-07-18은 계획 추진 승인이고, Validation 결과 승인 2025-08-01 및 적용 가능일 2025-08-04 이전에는 신규 공급 원료를 제조에 투입하지 않는다")], "", "두 날짜와 의미를 함께 명시"),
("G002", "DOC-098", "SUPPORTING", [(2, "2025-07-18 변경 승인 CHG-2507 승인 기록 DOC-023 2025-08-04 적용 가능일")], "", "추적 로그(원본은 DOC-023이라고 표시)"),
("G004", "DOC-042", "DIRECT", [(2, "함량 반복값 99.2, 100.1, 99.6 % 98.0–102.0 % 적합")], "", "'반복값' 세 건·범위·판정이 그대로 있음. G029 overlay에는 이미 포함"),
("G005", "DOC-061", "PARTIAL", [(2, "2주 2025-08-18 2025-08-18 99.9 / 1.5 / 6.2 4주 2025-09-01 2025-09-01 99.7 / 1.6 / 6.3 8주 2025-09-29 후속 보고서에서 확인")], "", "0·2·4주 값, 8주는 '후속 보고서에서 확인'"),
("G005", "DOC-064", "PARTIAL", [(2, "장기 주차 함량 % 수분 % pH 상태 0 100.1 1.4 6.2 완료 4 99.7 1.6 6.3 완료 8 99.4 1.7 6.3 완료")], "", "0·4·8주(+12·16주) 값, 2주 없음"),
("G005", "DOC-056", "PARTIAL", [(2, "장기 0주 25±2°C / 60±5% RH 6.2 / 100.1% / 1.4%")], "HN", "HN 지정. 0·4·8주 함량값 포함, 2주 없음 (HN 충돌 여부 검토)"),
("G007", "DOC-064", "DIRECT", [(1, "STB-0112는 장기·가속 시점 결과를 업데이트해 16주까지의 진행 상태를 요약한다"), (1, "효력일 메타데이터 2025-12-01")], "", "질문 '현재까지'를 최신 요약으로 해석할 경우. DOC-060 p2: '최종 질문에는 승인된 STB-0107 및 최신 STB-0112 상태를 확인해야 한다'"),
("G008", "DOC-072", "DIRECT", [(1, "수령 시 외부 공급업체 라벨의 RM-17 표기와 내부 자재 식별 라벨의 코드가 일치하지 않는 점이 발견됐다")], "HN", "HN 지정됐으나 DEV-2507-03 발견 사실을 직접 서술 (HN 충돌)"),
("G008", "DOC-098", "SUPPORTING", [(2, "2025-08-06 라벨 불일치 발견 L-2507 입고분 DEV-2507-03 조사")], "", "추적 로그"),
("G009", "DOC-071", "DIRECT", [(2, "조사 가설은 수기 전사 과정의 오류와 독립 대조 통제 부재이며")], "HN", "HN 지정됐으나 조사 원인을 서술 (HN 충돌)"),
("G009", "DOC-077", "DIRECT", [(1, "DEV-2507-03 조사에서 확인된 수기 Lot 전사 오류와 입고 단계 독립 대조 미흡")], "HN", "HN 지정됐으나 조사 결론을 인용 (HN 충돌, CAPA 문서)"),
("G010", "DOC-106", "DIRECT", [(2, "불출 품목·Lot·상태 RM-17 / L-2507 창고 상태 로그"), (2, "실제량 칭량 결과 12.498 kg")], "", "P-01 L-2507 RM-17 칭량·불출 기록 자체"),
("G010", "DOC-104", "SUPPORTING", [(2, "용기 라벨과 ERP/창고 상태, CoA, 수령 검사 및 불출 내역을 대조하고")], "", "Master 제조기록서. 체크박스 양식이며 실제 투입값 없음"),
("G010", "DOC-098", "SUPPORTING", [(2, "2025-08-12 불출·사용 상태 예시 P-01/L-2507 MBR·QA 해제 기록 확인")], "", "추적 로그"),
("G011", "DOC-104", "DIRECT", [(2, "변경된 라벨을 수령했다는 사실만으로 CoA 적합, 변경 승인, 자재 투입 승인까지 자동으로 결론내")], "", "질문(CoA 적합→변경 승인·투입 승인?)에 거의 그대로 답함"),
("G011", "DOC-021", "DIRECT", [(2, "CoA의 적합 결과는 입고 실물의 식별 확인이나 변경 승인 전체를 대체하지 않는다")], "HN", "HN 지정됐으나 직접 답 (HN 충돌)"),
("G012", "DOC-077", "DIRECT", [(2, "효과성 기준은 (1) SUP-02 연속 3개 입고 Lot에서 공급자 Lot·자재 코드·내부 Lot 간 불일치 0건")], "HN", "HN 지정됐으나 효과성 기준과 결과를 가장 구체적으로 기록. G028에서는 Gold (질문 간 라벨 불일치)"),
("G013", "DOC-071", "SUPPORTING", [(4, "CAPA-2507-01 반복 방지를 위한 공급자·입고 식별 CAPA")], "HN", "HN 지정. DEV-2507-03의 반복 방지 CAPA가 CAPA-2507-01임을 기록 — 두 CAPA 관계 판단의 보조 근거"),
("G014", "DOC-030", "SUPPORTING", [(3, "자료 목록에는 적용 가능한 안정성 프로토콜, 제품 P-01 및 Lot별 등록표")], "", "CHG-2507 Stability 영향평가의 검토 자료 목록"),
("G015", "DOC-002", "SUPPORTING", [(3, "예시 일정은 변경안 QA 승인 2025-07-18, 시험계획 승인 2025-07-20, 결과보고서 승인 2025-08-01, 적용 가능일 2025-08-04")], "", "네 사건 순서를 모두 담은 SOP 예시(변경번호 메타데이터 없음)"),
("G015", "DOC-029", "SUPPORTING", [(3, "VP-0412는 2025-07-20 승인된 사전 계획으로 식별하고, 수행 종료는 2025-07-31, 결과 보고서 VR-0412 v2.0 승인은 2025-08-01")], "", "계획·결과 승인 2개"),
("G015", "DOC-022", "SUPPORTING", [(3, "변경 승인 2025-07-18은 계획 추진 승인이고, Validation 결과 승인 2025-08-01 및 적용 가능일 2025-08-04")], "", "네 사건 중 3개"),
("G021", "DOC-021", "DIRECT", [(3, "입고 격리, 라벨-CoA-주문서 대조")], "", "공급처 변경 기록서의 위험 통제(라벨-CoA 대조)"),
("G021", "DOC-077", "DIRECT", [(2, "SUP-02 입고 6개 용기 전량 2025-08-07 대조 기록, 오기 라벨 통제 즉시 시정 완료(합성) 원라벨·CoA·내부 Lot 재대조")], "", "CAPA의 라벨·CoA 재대조 기록"),
("G021", "DOC-024", "SUPPORTING", [(2, "CoA와 실물 라벨 대조")], "", "교육 이행 확인(교육 내용)"),
("G022", "DOC-006", "DIRECT", [(1, "예시에서는 공급업체 라벨 양식의 내부 코드 누락과 입고 단계 식별통제를 개선한다"), (2, "공급자 양식 개정 내부 코드/개정일 누락 방지")], "", "질문 전제('내부 코드가 외부 라벨에 안 보임')와 문자 그대로 일치하는 유일한 문서(SOP 예시)"),
("G022", "DOC-077", "DIRECT", [(2, "SUP-02 입고 6개 용기 전량 2025-08-07 대조 기록, 오기 라벨 통제 즉시 시정 완료(합성) 원라벨·CoA·내부 Lot 재대조")], "HN", "HN 지정됐으나 즉시 시정 조치를 기록 (HN 충돌)"),
("G022", "DOC-073", "SUPPORTING", [(2, "조치 범위는 공급업체 라벨 정보 확인과 내부 라벨 발행 단계의 독립 대조 강화다")], "", "CAPA 조치 범위"),
("G023", "DOC-022", "DIRECT", [(1, "SUP-01에서 SUP-02로 공급처를 바꾸고 RM17-SPEC v1.4를 v2.0으로 개정하는 변경")], "HN", "HN 지정됐으나 DOC-021과 같은 수준의 규격 개정 근거 (HN 충돌)"),
("G023", "DOC-023", "SUPPORTING", [(1, "변경 승인 범위는 RM-17 공급처 SUP-01→SUP-02 및 규격 RM17-SPEC v1.4→v2.0")], "", "승인 기록의 규격 범위"),
("G024", "DOC-022", "DIRECT", [(1, "평가 경계는 P-01 및 평가 Lot L-2507이며 다른 제품과 Lot에 자동 확대하지 않는다")], "", "질문에 직접 답함 (DOC-100보다 직접적)"),
("G025", "DOC-021", "DIRECT", [(4, "한 시험값의 부적합을 평균으로 상쇄하지 않는다")], "", "CHG-2507 기록서 자체의 판단 기준 (필터 CHG-2507와 일치)"),
("G027", "DOC-005", "SUPPORTING", [(4, "사건 조치와 CAPA는 구분한다")], "", "Deviation SOP 일반 규칙"),
]
OVERRIDDEN = {"G021", "G022", "G023", "G025", "G029"}
EXTRA = {"G010": ["문서 간 기록 범위 충돌(DOC-071 투입 없음 vs DOC-091·106 칭량 기록)"],
         "G013": ["답을 직접 말하는 문장 없음(두 기록 관계 미기재)"],
         "G022": ["질문 전제와 원문 사건 불일치"],
         "G023": ["'최신' 표현 원문 없음"]}

# ---------------------------------------------------------------- verify quotes verbatim
bad = []
def check(doc, page, quote):
    if quote not in PAGE[doc].get(page, ""):
        bad.append((doc, page, quote))
for q, rows in G.items():
    for d, v, role, ev, *_ in rows:
        for pg, qt in ev: check(d, pg, qt)
for q, d, s, ev, lab, r in M:
    for pg, qt in ev: check(d, pg, qt)
if bad:
    for b in bad: print("QUOTE NOT FOUND:", b)
    raise SystemExit(1)

# consistency with Gold/overlay as loaded by the scan
for q, rows in G.items():
    assert sorted(d for d, *_ in rows) == SCAN[q]["gold"], (q, SCAN[q]["gold"])
for q, d, s, ev, lab, r in M:
    assert d not in SCAN[q]["gold"], (q, d)
    assert (lab == "HN") == (d in SCAN[q]["hard_negatives"]), (q, d, lab)
assert sum(len(v) for v in G.values()) == 48 and len(G) == 24

# metadata (doc number / title / file) from read-only DB snapshot
meta = json.load(open(S / "gold-audit-meta.json", encoding="utf-8"))

# ---------------------------------------------------------------- outputs
paths = {k: OUT / f"gold-audit-dev24{suf}" for k, suf in
         (("json", ".json"), ("docs", "-gold-docs.csv"), ("missing", "-missing-candidates.csv"), ("md", "-report.md"))}
for p in paths.values():
    if p.exists():
        raise SystemExit(f"{p.name} exists; refusing to overwrite")

def ev_str(ev): return " | ".join(f"p{pg}: {qt}" for pg, qt in ev)
counts = {k: 0 for k in ("CONFIRMED", "SUPPORTING", "SUSPECT", "UNVERIFIABLE")}
perq = {}
for q, rows in G.items():
    miss = [m for m in M if m[0] == q]
    docs = []
    for d, v, role, ev, scope, conf, note in rows:
        counts[v] += 1
        docs.append({"doc": d, "number": meta[d]["number"], "file": meta[d]["file"], "verdict": v, "role": role,
                     "evidence": [{"page": pg, "quote": qt} for pg, qt in ev], "scope": scope, "confusion": conf, "note": note})
    mc = [{"doc": d, "number": meta[d]["number"], "file": meta[d]["file"], "strength": s, "current_label": lab or "UNLABELED",
           "status": "MISSING_GOLD_CANDIDATE", "evidence": [{"page": pg, "quote": qt} for pg, qt in ev], "reason": r}
          for _, d, s, ev, lab, r in miss]
    issues = []
    if any(x["verdict"] in ("SUSPECT", "UNVERIFIABLE") for x in docs): issues.append("SUSPECT Gold")
    if any(x["strength"] == "DIRECT" and x["current_label"] != "HN" for x in mc): issues.append("직접 근거 누락 후보")
    if any(x["current_label"] == "HN" and x["strength"] == "DIRECT" for x in mc): issues.append("HN 충돌")
    issues += EXTRA.get(q, [])
    rec = ("검토 필요: " + ", ".join(issues)) if issues else ("유지 (보조 후보만 있음)" if mc else "유지")
    perq[q] = {"query": SCAN[q]["query"], "filters": SCAN[q]["filters"], "overlay_modified": q in OVERRIDDEN,
               "gold": SCAN[q]["gold"], "hard_negatives": SCAN[q]["hard_negatives"], "gold_docs": docs,
               "missing_candidates": mc, "issues": issues, "recommendation": rec}
summary = {"gold_docs": 48, **{k.lower(): v for k, v in counts.items()},
           "missing_candidates_total": len(M),
           "missing_candidates_by_strength": {s: sum(1 for m in M if m[2] == s) for s in ("DIRECT", "PARTIAL", "SUPPORTING")},
           "hn_conflicts_direct": sum(1 for m in M if m[4] == "HN" and m[2] == "DIRECT"),
           "queries_with_issues": [q for q in perq if perq[q]["issues"]],
           "unmodified_queries_with_issues": [q for q in perq if perq[q]["issues"] and q not in OVERRIDDEN]}
report = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
          "purpose": "Dev24 Gold independent verification against PDF text (read-only). No Gold/overlay change.",
          "method": "Question-derived answer signatures scanned over ALL 109 parsed PDFs (no search ranks), then manual reading; every quote verified verbatim against parsed page text.",
          "inputs": {"overlay_sha256": hashlib.sha256((OUT / "gold-overlay.json").read_bytes()).hexdigest(),
                     "pages_source": "pdf_parser.PdfPageService text of backend/dummy_data PDFs (109 docs)"},
          "verdict_definitions": {"CONFIRMED": "PDF 원문에 질문의 직접 근거가 있음", "SUPPORTING": "같은 대상의 보조 근거(부분·맥락)만 있음",
                                  "SUSPECT": "원문에서 질문 근거를 찾지 못함", "UNVERIFIABLE": "원문만으로 판단 불가"},
          "summary": summary, "per_query": perq}
paths["json"].write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

with open(paths["docs"], "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["query_id", "overlay_modified", "query", "doc", "document_number", "pdf_file", "verdict", "role", "evidence(page: quote)", "scope", "confusion_risk", "note"])
    for q, v in perq.items():
        for x in v["gold_docs"]:
            w.writerow([q, v["overlay_modified"], v["query"], x["doc"], x["number"], x["file"], x["verdict"], x["role"],
                        " | ".join(f"p{e['page']}: {e['quote']}" for e in x["evidence"]), x["scope"], x["confusion"], x["note"]])
with open(paths["missing"], "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["query_id", "query", "doc", "document_number", "pdf_file", "status", "strength", "current_label", "evidence(page: quote)", "reason"])
    for q, v in perq.items():
        for x in v["missing_candidates"]:
            w.writerow([q, v["query"], x["doc"], x["number"], x["file"], x["status"], x["strength"], x["current_label"],
                        " | ".join(f"p{e['page']}: {e['quote']}" for e in x["evidence"]), x["reason"]])

L = ["# Dev24 Gold 전수 검증 보고서 (읽기 전용)", "",
     f"담당: 최윤지 · 생성 {report['generated_at']} · SIMULATION / NOT FOR REGULATORY USE", "",
     "> Gold·overlay·질문을 수정하지 않았습니다. 검색 순위를 쓰지 않았습니다. Holdout(G031~G048)·LLM 미사용.",
     "> 근거 인용문은 모두 PDF 파싱 텍스트에 그대로 존재함을 스크립트로 확인했습니다(공백 정규화).", "",
     "## 요약", "",
     f"- Gold 문서 48건: CONFIRMED {counts['CONFIRMED']} · SUPPORTING {counts['SUPPORTING']} · SUSPECT {counts['SUSPECT']} · UNVERIFIABLE {counts['UNVERIFIABLE']}",
     f"- MISSING_GOLD_CANDIDATE {len(M)}건 (DIRECT {summary['missing_candidates_by_strength']['DIRECT']} · PARTIAL {summary['missing_candidates_by_strength']['PARTIAL']} · SUPPORTING {summary['missing_candidates_by_strength']['SUPPORTING']}), 그중 HN으로 지정된 직접 근거(HN 충돌) {summary['hn_conflicts_direct']}건",
     f"- 검토 필요 질문 {len(summary['queries_with_issues'])}개, 그중 기존 미수정 질문 {len(summary['unmodified_queries_with_issues'])}개: {', '.join(summary['unmodified_queries_with_issues'])}", "",
     "## 질문별 결과", "", "| G-ID | 질문 | 기존 Gold → 판정(근거 쪽) | 누락 후보 | 권고 |", "|---|---|---|---|---|"]
for q, v in perq.items():
    g = "<br>".join(f"{x['doc']} {x['verdict']} (p{','.join(str(e['page']) for e in x['evidence'])})" for x in v["gold_docs"])
    m = "<br>".join(f"{x['doc']} {x['strength']}{' [HN]' if x['current_label']=='HN' else ''} (p{','.join(str(e['page']) for e in x['evidence'])})" for x in v["missing_candidates"]) or "-"
    L.append(f"| {q}{' *' if v['overlay_modified'] else ''} | {v['query']} | {g} | {m} | {v['recommendation']} |")
L += ["", "`*` = overlay에서 이미 수정된 질문. 판정 근거 문장과 사유 전문은 CSV/JSON 참조.", "",
      "## 사용자 판단이 필요한 쟁점", ""]
for q, v in perq.items():
    notes = [f"{x['doc']}: {x['note']}" for x in v["gold_docs"] if x["note"]]
    notes += [f"{x['doc']}({x['strength']}{', HN' if x['current_label']=='HN' else ''}): {x['reason']}" for x in v["missing_candidates"] if x["strength"] != "SUPPORTING"]
    if v["issues"]:
        L.append(f"- **{q}** — " + "; ".join(notes))
L += ["", "## 한계", "",
      "- 근거 탐색은 질문 문구에서 정한 표현 패턴 + 수동 확장 검색으로 109건 전 페이지를 대상으로 했으나, 표현이 전혀 다른 근거는 놓칠 수 있습니다.",
      "- 표가 많은 페이지는 PDF 텍스트 추출 순서가 열 단위로 섞일 수 있습니다(G003·G025 DOC-037 메모 참고). 시각적 렌더링 대조는 하지 않았습니다.",
      "- DIRECT/PARTIAL/SUPPORTING 구분과 HN 충돌 판단은 검토자 판단이며 Gold 변경 결정이 아닙니다.", "",
      "파일: `gold-audit-dev24.json`, `gold-audit-dev24-gold-docs.csv`, `gold-audit-dev24-missing-candidates.csv` (storage/rag/dev24, Git 제외)."]
paths["md"].write_text("\n".join(L) + "\n", encoding="utf-8")
print(json.dumps(summary, ensure_ascii=False, indent=1))
for q, v in perq.items(): print(q, "|", v["recommendation"])
