# Dev24 Gold 전수 검증 보고서 (읽기 전용)

담당: 최윤지 · 생성 2026-11-08T13:02:59+00:00 · SIMULATION / NOT FOR REGULATORY USE

> Gold·overlay·질문을 수정하지 않았습니다. 검색 순위를 쓰지 않았습니다. Holdout(G031~G048)·LLM 미사용.
> 근거 인용문은 모두 PDF 파싱 텍스트에 그대로 존재함을 스크립트로 확인했습니다(공백 정규화).

## 요약

- Gold 문서 48건: CONFIRMED 37 · SUPPORTING 9 · SUSPECT 2 · UNVERIFIABLE 0
- MISSING_GOLD_CANDIDATE 36건 (DIRECT 20 · PARTIAL 3 · SUPPORTING 13), 그중 HN으로 지정된 직접 근거(HN 충돌) 8건
- 검토 필요 질문 15개, 그중 기존 미수정 질문 11개: G001, G002, G004, G007, G008, G009, G010, G011, G012, G013, G024

## 질문별 결과

| G-ID | 질문 | 기존 Gold → 판정(근거 쪽) | 누락 후보 | 권고 |
|---|---|---|---|---|
| G001 | CHG-2507 변경 전후 공급업체와 규격 버전을 알려줘 | DOC-021 CONFIRMED (p2,1) | DOC-022 DIRECT (p1)<br>DOC-023 DIRECT [HN] (p1)<br>DOC-045 DIRECT (p2) | 검토 필요: 직접 근거 누락 후보, HN 충돌 |
| G002 | 변경 승인 날짜와 실제 적용할 수 있는 날짜는 각각 언제야? | DOC-021 CONFIRMED (p1)<br>DOC-023 CONFIRMED (p1,3) | DOC-022 DIRECT (p3)<br>DOC-098 SUPPORTING (p2) | 검토 필요: 직접 근거 누락 후보 |
| G003 | VP-0412에서 정한 함량 사전 수용기준과 시료 수 | DOC-037 CONFIRMED (p2,2) | - | 유지 |
| G004 | Validation 반복 측정 세 건의 수치와 범위 판정 | DOC-036 CONFIRMED (p2) | DOC-042 DIRECT (p2) | 검토 필요: 직접 근거 누락 후보 |
| G005 | Stability 장기 0·2·4·8주 시점의 함량값을 표로 줘 | DOC-058 CONFIRMED (p2,2)<br>DOC-057 SUPPORTING (p2,1) | DOC-061 PARTIAL (p2)<br>DOC-064 PARTIAL (p2)<br>DOC-056 PARTIAL [HN] (p2) | 유지 (보조 후보만 있음) |
| G007 | 현재까지 안정성 요약 결론과 승인일 | DOC-056 CONFIRMED (p1,1) | DOC-064 DIRECT (p1,1) | 검토 필요: 직접 근거 누락 후보 |
| G008 | DEV-2507-03에서 최초 발견한 건 뭐야? | DOC-071 CONFIRMED (p1) | DOC-072 DIRECT [HN] (p1)<br>DOC-098 SUPPORTING (p2) | 검토 필요: HN 충돌 |
| G009 | 라벨 표시가 왜 달랐다고 조사에서 결론냈어? | DOC-072 CONFIRMED (p3,3) | DOC-071 DIRECT [HN] (p2)<br>DOC-077 DIRECT [HN] (p1) | 검토 필요: HN 충돌 |
| G010 | 해당 원자재가 제조에 투입됐는지 기록으로 확인해줘 | DOC-071 CONFIRMED (p2,2)<br>DOC-091 CONFIRMED (p2) | DOC-106 DIRECT (p2,2)<br>DOC-104 SUPPORTING (p2)<br>DOC-098 SUPPORTING (p2) | 검토 필요: 직접 근거 누락 후보, 문서 간 기록 범위 충돌(DOC-071 투입 없음 vs DOC-091·106 칭량 기록) |
| G011 | CoA가 적합이면 QA 변경 승인이나 투입 승인도 된 거야? | DOC-023 SUPPORTING (p3)<br>DOC-091 SUPPORTING (p1)<br>DOC-094 CONFIRMED (p1,3) | DOC-104 DIRECT (p2)<br>DOC-021 DIRECT [HN] (p2) | 검토 필요: 직접 근거 누락 후보, HN 충돌 |
| G012 | CAPA 효과성은 어떤 조건으로 확인했어? | DOC-006 SUPPORTING (p1)<br>DOC-073 CONFIRMED (p2) | DOC-077 DIRECT [HN] (p2) | 검토 필요: HN 충돌 |
| G013 | CAPA-2507-01과 DEV-2507-03-CAPA는 같은 기록이야? | DOC-073 CONFIRMED (p1,1)<br>DOC-077 CONFIRMED (p1,1) | DOC-071 SUPPORTING [HN] (p4) | 검토 필요: 답을 직접 말하는 문장 없음(두 기록 관계 미기재) |
| G014 | 변경 영향평가에서 검토 대상으로 삼은 품질 자료는? | DOC-022 CONFIRMED (p3) | DOC-030 SUPPORTING (p3) | 유지 (보조 후보만 있음) |
| G015 | 변경관리에서 QA 승인, 검증 계획 승인, 결과 승인, 적용 가능일 순서 | DOC-021 SUPPORTING (p1)<br>DOC-023 CONFIRMED (p3)<br>DOC-036 SUPPORTING (p1,1)<br>DOC-037 SUPPORTING (p1) | DOC-002 SUPPORTING (p3)<br>DOC-029 SUPPORTING (p3)<br>DOC-022 SUPPORTING (p3) | 유지 (보조 후보만 있음) |
| G016 | P-01 L-2507에 해당하는 원자재 공급업체 성적서 문서번호 | DOC-094 CONFIRMED (p1) | - | 유지 |
| G021 * | RM-17 원료 공급자 바꾸면서 성적서랑 라벨 정보를 어떻게 확인했어? | DOC-071 CONFIRMED (p2,2)<br>DOC-072 CONFIRMED (p2)<br>DOC-094 SUPPORTING (p3) | DOC-021 DIRECT (p3)<br>DOC-077 DIRECT (p2)<br>DOC-024 SUPPORTING (p2) | 검토 필요: 직접 근거 누락 후보 |
| G022 * | 내부 자재 코드가 외부 라벨에 안 보였을 때 어떤 조치했어? | DOC-071 CONFIRMED (p2,2)<br>DOC-072 CONFIRMED (p2) | DOC-006 DIRECT (p1,2)<br>DOC-077 DIRECT [HN] (p2)<br>DOC-073 SUPPORTING (p2) | 검토 필요: 직접 근거 누락 후보, HN 충돌, 질문 전제와 원문 사건 불일치 |
| G023 * | RM17-SPEC 최신 규격은? | DOC-021 CONFIRMED (p2)<br>DOC-027 CONFIRMED (p1)<br>DOC-094 SUSPECT (p1) | DOC-022 DIRECT [HN] (p1)<br>DOC-023 SUPPORTING (p1) | 검토 필요: SUSPECT Gold, HN 충돌, '최신' 표현 원문 없음 |
| G024 | 다른 제품이나 Lot에도 변경 승인 적용된다고 볼 수 있어? | DOC-021 CONFIRMED (p2)<br>DOC-023 CONFIRMED (p1)<br>DOC-100 SUSPECT (p1,2) | DOC-022 DIRECT (p1) | 검토 필요: SUSPECT Gold, 직접 근거 누락 후보 |
| G025 * | 반복 값 중 하나가 기준을 벗어나면 평균으로 통과시킬 수 있어? | DOC-003 CONFIRMED (p3)<br>DOC-007 CONFIRMED (p3)<br>DOC-037 CONFIRMED (p2) | DOC-021 DIRECT (p4) | 검토 필요: 직접 근거 누락 후보 |
| G027 | 원인 조사 결과와 CAPA 완료를 한 문서로 볼 수 있어? | DOC-072 CONFIRMED (p2,4)<br>DOC-073 CONFIRMED (p1)<br>DOC-077 SUPPORTING (p2) | DOC-005 SUPPORTING (p4) | 유지 (보조 후보만 있음) |
| G028 | 효과성 확인 자료 중 세 Lot 기록이 빠져있으면 완료 처리해도 돼? | DOC-006 CONFIRMED (p4,3)<br>DOC-073 CONFIRMED (p2,2)<br>DOC-077 CONFIRMED (p2) | - | 유지 |
| G029 * | 공급업체 CoA 수치 말고 Validation 시험의 함량 결과는? | DOC-036 CONFIRMED (p2)<br>DOC-042 CONFIRMED (p2) | - | 유지 |
| G030 | 요약이 아니라 장기 4주(LT-2507-T04) 원자료 레코드 자체를 찾고 싶어 | DOC-058 CONFIRMED (p2) | - | 유지 |

`*` = overlay에서 이미 수정된 질문. 판정 근거 문장과 사유 전문은 CSV/JSON 참조.

## 사용자 판단이 필요한 쟁점

- **G001** — DOC-022(DIRECT): 같은 CHG-2507 영향평가에 전후 공급처·규격 버전 명시; DOC-023(DIRECT, HN): Hard Negative로 지정됐으나 질문 답을 그대로 포함 (HN 충돌); DOC-045(DIRECT): VR-0423 변경 전후 비교표
- **G002** — DOC-022(DIRECT): 두 날짜와 의미를 함께 명시
- **G004** — DOC-042(DIRECT): '반복값' 세 건·범위·판정이 그대로 있음. G029 overlay에는 이미 포함
- **G007** — DOC-056: '현재까지'를 최신 요약으로 해석하면 DOC-064도 필요; DOC-064(DIRECT): 질문 '현재까지'를 최신 요약으로 해석할 경우. DOC-060 p2: '최종 질문에는 승인된 STB-0107 및 최신 STB-0112 상태를 확인해야 한다'
- **G008** — DOC-072(DIRECT, HN): HN 지정됐으나 DEV-2507-03 발견 사실을 직접 서술 (HN 충돌)
- **G009** — DOC-072: 원문 표현은 '가설을 확인했다'(확정 원인 표현과 차이); DOC-071(DIRECT, HN): HN 지정됐으나 조사 원인을 서술 (HN 충돌); DOC-077(DIRECT, HN): HN 지정됐으나 조사 결론을 인용 (HN 충돌, CAPA 문서)
- **G010** — DOC-071: 격리 자재 기준 '투입 없음'; DOC-091: DOC-071의 '투입 기록 없음'과 DOC-091·106의 RM-17/L-2507 12.498 kg 칭량 기록 사이 범위(격리 용기 vs Lot 전체) 관계가 원문에 명시되지 않음 → 사용자 검토; DOC-106(DIRECT): P-01 L-2507 RM-17 칭량·불출 기록 자체
- **G011** — DOC-023: CoA와 승인의 관계를 직접 말하는 문장 없음. 변경 승인 단계 근거로만 보조; DOC-091: 투입은 QA 자재 상태 확인 후라는 보조 근거. CoA 언급은 '대조' 항목뿐; DOC-104(DIRECT): 질문(CoA 적합→변경 승인·투입 승인?)에 거의 그대로 답함; DOC-021(DIRECT, HN): HN 지정됐으나 직접 답 (HN 충돌)
- **G012** — DOC-006: 절차서 예시 기준. '확인했어'(실제 수행)의 직접 근거는 CAPA 기록; DOC-077(DIRECT, HN): HN 지정됐으나 효과성 기준과 결과를 가장 구체적으로 기록. G028에서는 Gold (질문 간 라벨 불일치)
- **G013** — DOC-073: 두 기록의 관계(동일/별개)를 직접 말하는 문장은 어느 PDF에도 없음. 문서번호·승인일(2025-09-01 vs 2025-09-10) 차이만 확인 가능; DOC-077: 위와 같음. DOC-073 본문에 CAPA-2507-01 언급 없음
- **G021** — DOC-094: CoA 자체의 검토 항목. 라벨 정보 확인 내용은 없음; DOC-021(DIRECT): 공급처 변경 기록서의 위험 통제(라벨-CoA 대조); DOC-077(DIRECT): CAPA의 라벨·CoA 재대조 기록
- **G022** — DOC-071: 전제 차이: 원문 사건은 내부 전사 라벨의 Lot 코드 '불일치'이며 '외부 라벨에 내부 코드가 안 보임'이 아님; DOC-072: 전제 차이 동일; DOC-006(DIRECT): 질문 전제('내부 코드가 외부 라벨에 안 보임')와 문자 그대로 일치하는 유일한 문서(SOP 예시); DOC-077(DIRECT, HN): HN 지정됐으나 즉시 시정 조치를 기록 (HN 충돌)
- **G023** — DOC-021: '최신'이라는 표현은 어느 PDF에도 없음. v2.0이 개정본이라는 사실로 추론; DOC-094: 4쪽 전체에 'RM17-SPEC'·규격 버전 값 없음(사용자가 이전에 유지 결정); DOC-022(DIRECT, HN): HN 지정됐으나 DOC-021과 같은 수준의 규격 개정 근거 (HN 충돌)
- **G024** — DOC-100: 다른 제품·Lot 적용 여부에 대한 문장 없음. DOC-021/023을 가리키는 상호참조 인덱스; DOC-022(DIRECT): 질문에 직접 답함 (DOC-100보다 직접적)
- **G025** — DOC-007: 제조기록서 절차 맥락; DOC-037: 표 추출상 '금지'가 다음 칸에 위치('… 각 시료 개별값 금지'); DOC-021(DIRECT): CHG-2507 기록서 자체의 판단 기준 (필터 CHG-2507와 일치)

## 한계

- 근거 탐색은 질문 문구에서 정한 표현 패턴 + 수동 확장 검색으로 109건 전 페이지를 대상으로 했으나, 표현이 전혀 다른 근거는 놓칠 수 있습니다.
- 표가 많은 페이지는 PDF 텍스트 추출 순서가 열 단위로 섞일 수 있습니다(G003·G025 DOC-037 메모 참고). 시각적 렌더링 대조는 하지 않았습니다.
- DIRECT/PARTIAL/SUPPORTING 구분과 HN 충돌 판단은 검토자 판단이며 Gold 변경 결정이 아닙니다.

파일: `gold-audit-dev24.json`, `gold-audit-dev24-gold-docs.csv`, `gold-audit-dev24-missing-candidates.csv` (storage/rag/dev24, Git 제외).
