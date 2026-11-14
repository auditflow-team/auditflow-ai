# E2E 시연 시나리오 (초안)

담당: 유수환 · 상태: **초안** (2026-11-06 갱신: 합의·구현 반영) · 기준 데이터: [`backend/dummy_data/`](../backend/dummy_data/README.md) (합성 문서 109건)

> ⚠️ **SIMULATION / NOT FOR REGULATORY USE** — 모든 인물·문서·기록은 합성 데이터입니다.

감사관 요청 하나가 **접수 → Action Item → 검색 → 증빙 검증 → QA → 공개 승인 → ZIP Export**까지 가는 시연 대본입니다.
각 모듈 담당자가 "시연에서 내 기능이 어떤 입력을 받고 무엇을 보여줘야 하는지" 확인하는 기준으로 씁니다.

- 단계 번호는 [ADR-007](architecture-decisions.md#adr-007-업무-파이프라인-v02-12단계)의 12단계를 따릅니다.
- 문서 ID(`DOC-xxx`)는 xlsx 문서목록의 더미 키입니다. 시스템에서는 DocRef(UUID·버전·해시)로 다룹니다.
- 증빙 유형 코드와 부서 코드는 [master-data.md](master-data.md)의 확정 값입니다.
- Action Item은 감사관별 번호(`A-01` …, contracts §3.1 "감사관 명단과 번호", 서버가 붙임)로 씁니다. §5 평가 시나리오와 `tests/e2e/scenarios.json`의 `AI-01` 등은 **테스트 키**라 그대로 둡니다 (S1은 감사관 A 한 명의 요청이라 `AI-01` = `A-01`).
- 이 문서는 시연 순서와 기대 결과만 정합니다. 각 단계의 **구현 방식은 담당자 자율**이고, 계약은 [contracts.md](contracts.md)를 따릅니다.

---

## 1. 시연 설정

| 항목 | 값 |
|---|---|
| 감사 건 | `AUD-2026-01` — 2026-11-05 하루 감사 (FDA 모의 감사) |
| 메인 시나리오 | 원자재 RM-17 변경 **CHG-2507**의 Validation · Stability · Deviation 확인 |
| 기준 범위 | 제품 **P-01** · Lot **L-2507** · 변경 **CHG-2507** |
| 등장 역할 | 감사관, Scribe(Front Room 기록), Back Room Lead, 담당자(부서별 1명), 책임자(담당자마다 등록), QA(공개 승인), 일정 담당자, QA Head |
| 감사관 | 시드 2명: 감사관 A · 감사관 B (가상 인물, contracts §3.1). 감사관 등록 API는 세션 시작 방식(§9)과 함께 정함 |
| 시연 인원 | [`demo_people.py`](../backend/app/demo_people.py) 9명 (합성 이름): Scribe 윤재민(`scribe-1`) · Back Room Lead·일정 담당자 서지우(`lead-1`) · 담당자 김도윤(`val-1`)·정하은(`val-2`)·박민준(`qa-2`) · 책임자 이서연(`qa-1`) · QA 공개 승인·QA Head 최현우(`head-1`) |
| 시연 시간 목표 | 약 10분 (TBD) |

역할 값은 contracts §1에서 합의됐습니다(2026-11-06). 시연은 왼쪽 사이드바 프로필(사진·이름을 누름)의 **시연용 역할 전환**(사람 1명 + 지금 행동하는 역할 1개, 실제 로그인 아님, #78)으로 역할을 바꿔 가며 진행하고, 서버는 고른 사람·역할이 등록돼 있는지 모든 API에서 다시 확인합니다(#88).

담당자·책임자 배정, Front Room 문서 열기, 결과 표시는 [제안 문서](proposal-assignment-front-room.md)에서 **합의**됐고(P6 제외), 인원 등록표는 [DB 방식](proposal-people-registry.md)으로 바뀌었습니다 (2026-11-06).

## 2. 한눈에 보기

```
[Front Room]                [Back Room]                                               [Schedule · Front Room]        [Post-Audit]
요청 ─▶ Action Item 3건 ─▶ 검색 후보 ─▶ 증빙 선택·제출 ─▶ Rule Engine ─▶ 책임자 review ─▶ 일정 배치 ─▶ 문서 열기·결과 표시 ─▶ 종료·ZIP
 (2)   (3 추출 · 4 확인·배정)  (5)          (6)            (6·7 자동)      (8 + 공개 승인)     (9)        (Release Gate)            (11·12)
                                              └── 함정 문서 선택 → Error Ticket → 보완 → 재검증
```

| Action Item | 내용 | 정답 증빙 | 규칙 함정 (검색에 나옴 → 기대 오류) | 범위 함정 (검색에서 먼저 빠짐) |
|---|---|---|---|---|
| **A-01** Validation | CHG-2507 변경의 Validation 계획·결과 | DOC-036 `VR-0412` v2.0, DOC-037 `VP-0412` v1.0 (변경 승인 기록 DOC-023은 변경관리 Action Item 대상 → 참고) | DOC-039 `VP-0412-OLD` v0.9 (`WRONG_VERSION`), DOC-040 `VR-0412-SIG` 검토본 (`UNAPPROVED`), DOC-041 `VR-0412-ATT` 원자료 누락 (`DOC_MISSING`), DOC-099 `EMAIL-2507` 내부 참고 전용 (`RESTRICTED`) | DOC-038 `VR-0398`, DOC-047 (`SCOPE_MISMATCH`) |
| **A-02** Stability | 변경 원자재 안정성 시험 | DOC-056 `STB-0107`, DOC-058 `STB-0107-DATA` (계획서 DOC-057은 참고) | DOC-060 `STB-0107-DRAFT` 중간 검토본 (`UNAPPROVED`) | DOC-059 `STB-0108`, DOC-069 (`SCOPE_MISMATCH`) |
| **A-03** Deviation·CAPA | 변경 관련 일탈과 조치 | DOC-071 `DEV-2507-03`, DOC-072 `DEV-2507-03-INV`, DOC-073 `DEV-2507-03-CAPA` | DOC-074 `DEV-2507-03-DRAFT` (`UNAPPROVED`), DOC-075 `DEV-2507-03-REDACT` (`RESTRICTED`), DOC-078 `DEV-2507-LOG` (`DOC_MISSING`) | DOC-076 `DEV-2507-04`, DOC-089, DOC-090 (`SCOPE_MISMATCH`) |

정답·함정 구분과 기대 오류 코드는 xlsx 문서목록의 "시나리오 관계"와 U열 "기대 오류 코드"를 따르고, 기계용 정답은 [`tests/e2e/scenarios.json`](../tests/e2e/scenarios.json) S1입니다 (`expected_verdicts`). 범위 함정은 검색이 범위 칸으로 먼저 거르므로(contracts §5-A) Top 5에 나오지 않습니다.

---

## 3. 단계별 대본

### 장면 1. Front Room — 요청 접수 (단계 2~4) · 유수환

**대화 (Scribe 기록)**

| # | 화자 | 내용 | 감사 요청 등록 |
|---|---|---|:---:|
| M1 | 감사관 A → Scribe (발화자: 감사관 A) | [요청] 2025년 7월 원자재 변경(CHG-2507) 건으로 Validation Report와 Stability Test 자료를 보여주세요. 관련 Deviation도 있었나요? | ✅ |
| M2 | Host | Validation Report부터 확인 후 보여드리겠습니다. | — |

`[요청]` 표시는 xlsx 메타데이터정의의 "요청 표기" 규칙을 따릅니다. Action Item으로 만들 대화에만 붙입니다.

**기대 결과**

1. Scribe(윤재민)가 M1을 감사 요청으로 등록하면 Action Item **DRAFT(확인 대기) 3건**이 원문 순서대로 생기고, 화면에는 A-01~A-03으로 보입니다. Back Room Lead에게 🔔 "확인해 주세요".
   - 증빙 유형이 서로 다른 부서로 가면 추출 직후 DRAFT 단계에서 나눠 제안합니다. 확인 화면에서 한 건으로 합쳐도 확정되며, 첫 번째 증빙 코드의 부서로 배정합니다 (2026-11-13 ADR-018). M1의 세 건은 각각 한 부서라 나눌 것이 없습니다.
2. Back Room Lead(서지우)가 확인 화면에서 확정합니다.
   - 범위: 변경번호 CHG-2507은 추출되고, 제품·Lot은 비어 있습니다 (미확인). 사용자가 **P-01 / L-2507을 입력**합니다.
   - 시연 포인트: 빈 칸을 그냥 두면 확정 버튼이 꺼져 있고, "제한 없음"을 체크해야만 확정할 수 있습니다 (contracts §3.1). → 2026-11-11 변경 제안(PROPOSED, contracts §3.1): 범위 칸은 화면에서 숨기고 자동 추출 값을 그대로 씀(검색 필터 유지), 추출되지 않은 칸만 [확인] 때 '제한 없음'. 설명에서 키워드(코드·연월·증빙 이름)를 강조
   - 다른 부서 증빙(예: A-01에 `변경관리`)을 같은 카드에 넣으면 저장되지 않고 "새 Action Item으로 추가"를 안내합니다 (제안 P2).
3. 확정하면 `CONFIRMED` → 부서 매핑([master-data §3](master-data.md#3-부서-매핑--departments_forevidence_codes), 확정) → 인원 등록표(DB `people`·`default_assignees`)로 **담당자 1명·책임자 1명** 자동 배정 → `ASSIGNED`(배정 완료), 담당자에게 🔔. A-01·A-02 → 김도윤 / 이서연, A-03 → 박민준 / 이서연.
4. 시연 포인트 — **담당자 변경**: A-02 담당자 김도윤이 "내 담당 아님"으로 같은 부서 정하은(`val-2`)에게 넘깁니다. 책임자는 새 담당자의 등록 책임자(이서연)로 자동으로 바뀝니다 (합의 P5, 현재 담당자 본인만 가능).

| AI | 추출 제목 (예) | 증빙 유형 | 범위 (추출 → 확정) | 부서 (확정 규칙) |
|---|---|---|---|---|
| A-01 | Validation Report | `VALIDATION` | 변경 CHG-2507 → P-01 / L-2507 / CHG-2507 | Validation |
| A-02 | Stability Test 자료 | `STABILITY` | 변경 CHG-2507 → P-01 / L-2507 / CHG-2507 | Validation |
| A-03 | Deviation 기록 | `DEVIATION` → 확인 화면에서 `CAPA` 추가 (같은 QA 부서라 가능) | 변경 CHG-2507 → P-01 / L-2507 / CHG-2507 | QA |

부서 매핑은 "누가 자료를 모으는지"를 정하며, 문서의 소유 부서와 비교하지 않습니다 (master-data §3). 그래서 A-01은 Validation 부서가 모으지만 정답 VR-0412의 소유 부서는 QA입니다. 검색 권한은 부서가 아니라 사용자 권한·문서 공개 등급으로 계산하기로 합의돼(contracts §5-A, 2026-11-06) 이 문서도 검색됩니다.

**Audit Trail**: `AUDIT_REQUEST_CREATED`, `ACTION_ITEMS_EXTRACTED`, `ACTION_ITEM_CONFIRMED`(범위 포함), `DEPARTMENT_ASSIGNED`, `ASSIGNEE_CHANGED`

> **검색이 없는 PC에서 시연할 때 (2026-11-10)**: 검색 모델·색인이 없으면 장면 2의 증빙 후보를 받을 수 없습니다. 시드 뒤 `python -m scripts.seed_demo_progress --files dummy_data`를 한 번 돌리면 A-01(Validation Report)은 **감사 대기 + 공개 승인**, A-02(Stability Test)는 **책임자 검토 대기**까지 같은 서버 함수로 미리 진행됩니다. 그러면 장면 4(책임자 승인·공개 승인, A-02)부터 장면 7까지는 화면에서 그대로 시연할 수 있습니다. 증빙은 S1 정답 증빙(DOC-036·037·056·058)이고 '직접 첨부'로 표시되며, 검색 기록은 남지 않습니다. A-03(Deviation·CAPA)은 **배정까지만** 해 두고 증빙을 붙이지 않습니다 — 검색이 있는 환경에서 장면 2-A(Top 5 확인·선택)를 직접 시연하기 위한 건입니다 (2026-11-11 추가).

### 장면 2. Back Room — 검색과 증빙 선택 (단계 5~6) · 최윤지 · 신예림

1. Back Room에서 A-01을 선택합니다. 검색 패널(최윤지)이 후보를 최대 5건 보여줍니다.
   - 후보에는 정답과 규칙 함정이 섞일 수 있습니다. **검색 점수는 표시용**이고, 적격성 판단에 쓰지 않습니다 (contracts §0-6).
   - 후보마다 **미리 검사 배지**("걸린 항목 없음 / 막는 오류 / 확인 필요", [evidence.md](evidence.md))가 붙습니다. 참고용이며 상태·기록을 바꾸지 않습니다.
2. 시연 포인트 — **안전장치 두 겹**: DOC-039 `VP-0412-OLD` v0.9에는 미리 검사 "막는 오류" 배지가 보입니다. 담당자가 배지를 무시하고 후보로 보내 증빙으로 골라 제출합니다.
3. Rule Engine(신예림)이 `WRONG_VERSION`(BLOCKING)을 냅니다. A-01은 `SUBMITTED`(검증 중) → `COLLECTING`(수집 중)으로 돌아가고, Error Ticket이 생겨 Back Room **Error 탭에 🤖 규칙 검증**으로 보입니다. 배지가 참고용이어도 최종 판정은 서버가 막는다는 것을 보여 줍니다.

**Audit Trail**: `SEARCH_EXECUTED`, `EVIDENCE_SELECTED`, `EVIDENCE_SUBMITTED`, `VALIDATION_RUN`, `ERROR_TICKET_CREATED`

### 장면 2-A. Back Room — 관련 문서 Top 5 확인·선택 (A-03 Deviation·CAPA) · 유수환 (검색: 최윤지 · 증빙: 신예림)

> 2026-11-11 추가 (초안). 실제 검색 결과로만 보여 줍니다 — 검색 결과를 꾸며 넣는 Mock은 없습니다. 검색이 준비되지 않은 PC에서는 검색 패널에 "검색 결과를 불러오지 못했습니다"가 나오고, 이 장면은 건너뜁니다.

**준비 (검색이 있는 E2E 스택, [infra/e2e/README.md](../infra/e2e/README.md))**: §1 스택·시드 → §2 `copy_chunks --execute`(청크 복사) → 시연 준비 `$C run --rm --no-deps -T backend python -m scripts.seed_demo_progress --files dummy_data` → `$C up -d backend frontend` → http://localhost:5174/?api=real

1. 역할 전환에서 **박민준 `qa-2` / ASSIGNEE**(A-03 담당자)를 고릅니다. Back Room 목록에서 **A-03 Deviation·CAPA**(배정됨)를 클릭하면 목록이 접히고 오른쪽 작업 창 "관련 문서 Top 5"가 열립니다. "진행할 사람" 줄이 초록이면 지금 역할로 진행할 수 있습니다.
2. 검색 패널 위 **추천 검색어**(`Deviation CAPA CHG-2507`, 제목 + 변경번호)를 [복사]해 검색 입력에 넣고 [검색]. 범위(P-01 / L-2507 / CHG-2507)는 서버가 먼저 걸러, 범위 함정(DOC-076·089·090)은 나오지 않습니다.
3. **문서 확인**: 결과 5건마다 문서 번호·버전·미리 검사 배지를 보고, 열어서(PDF) 내용이 이 건에 맞는지 봅니다. 시연 포인트 — 검색 순위 ≠ 증빙 적격: `DEV-2507-03-DRAFT`(DOC-074, `UNAPPROVED`)·`DEV-2507-03-REDACT`(DOC-075, `RESTRICTED`)가 결과에 섞여 나올 수 있고, 미리 검사 배지가 "막는 오류"로 표시됩니다.
4. **Top 5에서 선택**: 정답 DOC-071 `DEV-2507-03`·DOC-072 `-INV`·DOC-073 `-CAPA`를 [후보로 보내기] → 오른쪽 증빙 패널 '증빙' 탭에서 [선택] → [제출하고 검증] → 통과하면 `QA_REVIEW`(검토 대기). 함정 문서를 함께 고르면 장면 3처럼 Error 탭에 🤖로 나타납니다.
5. 결과 5건 안에 정답 3건이 다 들어 있는지는 **검색 품질에 따라 다릅니다** (미측정, 이 시나리오의 Top 5 결과는 실행해 본 뒤 적음).

**Audit Trail**: `SEARCH_EXECUTED`, `EVIDENCE_SELECTED`, `EVIDENCE_SUBMITTED`, `VALIDATION_RUN`

### 장면 3. Error Ticket — 보완과 재검증 (단계 7) · 신예림

1. Error 탭에 A-01 `WRONG_VERSION` 티켓(🤖)이 보입니다 (`OPEN → ASSIGNED → FIX_IN_PROGRESS`).
2. 담당자가 DOC-039를 제외하고 **다시 고르기**(Top 5)로 DOC-037 `VP-0412` v1.0을 골라 다시 제출합니다. 파일 업로드는 표시만 하는 Mock입니다.
3. 재검증 통과 → 티켓 `RECHECK → RESOLVED`, A-01은 `QA_REVIEW`(검토 대기)로 가고 책임자에게 🔔.

**Audit Trail**: `EVIDENCE_EXCLUDED`, `EVIDENCE_SELECTED`, `EVIDENCE_SUBMITTED`, `VALIDATION_RUN`, `ERROR_TICKET_STATUS_CHANGED`

### 장면 4. 책임자 review와 공개 승인 (단계 8) · 신예림

상태 값은 기존 `QA_REVIEW`(화면: 검토 대기)이고, 결정하는 사람은 그 Action Item의 **책임자**입니다 (P6, 최윤지 확인 대기 — contracts §9). 서버는 이미 그 건의 `reviewer_id`만 결정하게 막습니다 (#98, 아니면 403 `ACCESS_DENIED`, `details.reason` = `NOT_ITEM_REVIEWER`).

> **역할 전환** (사이드바 프로필): 검토 승인·반려 → **이서연 `qa-1` / REVIEWER** (A-01의 책임자) · 공개 승인·무효화 → **최현우 `head-1` / QA**. 다른 역할로 누르면 403입니다.

1. A-01의 책임자 이서연이 증빙을 review하고 승인합니다 → `AUDIT_READY`(감사 대기). 일정 담당자와 QA에게 🔔.
   - (선택 장면) 반려하면 사유를 적고(필수) `COLLECTING`으로 돌아가며, 같은 처리 안에서 **사람이 만드는 Error Ticket `OTHER`**(`created_stage`·`created_by`·`reason`)가 1건 생깁니다. Error 탭에 👤 책임자 반려로 보이고 담당자에게 사유와 함께 🔔. 담당자가 고쳐 다시 제출하고 책임자가 승인하면 티켓은 자동 해결됩니다 (contracts §4.3, PROPOSED).
2. 시연 포인트 — **`AUDIT_READY` ≠ 공개 승인**: 이 시점에는 아직 아무 문서도 Front Room에서 열 수 없습니다.
3. 공개 승인은 **QA만** 합니다 (합의 P7, #98: QA 역할이 아니면 403 `ACCESS_DENIED`, `details.reason` = `ROLE_NOT_ALLOWED`). 시연에서는 책임자와 다른 사람인 **최현우**(QA)가 감사 대기 단계에서 문서 버전 단위로 공개 승인합니다.
   - 장면 6을 위해 **DOC-036 `VR-0412` v2.0만 먼저 승인**하고, DOC-037 `VP-0412` v1.0은 아직 승인하지 않습니다.
   - (계약상 가능) 책임자가 QA 역할도 있으면 검토 화면에서 공개 승인도 함께 할 수 있습니다 (API·기록은 따로).

**Audit Trail**: `QA_REVIEW_DECIDED`, `RELEASE_APPROVED`

### 장면 5. Ready & Schedule (단계 9) · 유수환 (알림: 최윤지)

1. 일정 담당자 서지우가 감사 대기(`AUDIT_READY`) 목록의 A-01을 **감사관 A 열**의 빈 시간에 배치합니다. 배치하면 바로 확정(`CONFIRMED`)되고 `SCHEDULE_CONFIRMED`가 남습니다. 같은 감사관의 확정 칸(고정 일정·휴식 포함)과 시간이 겹치면 409 `SCHEDULE_CONFLICT` (contracts §3.4).
2. 담당자·책임자에게 30분 전·10분 전 알림이 갑니다 (받는 사람은 보낼 때 다시 읽음, 최윤지 알림 엔진 #59·#84). Room 현황(하단 한 줄 · Command Center 애니메이션)은 상태·일정으로 자동 계산합니다: 시작 10분 전이면 복도, 일정 시작~끝에는 Front Room ([command-center.md ④](command-center.md)).
3. 확정 일정이 있는 Action Item은 **다시 열 수 없습니다**(409). 다시 열어야 하면 일정 담당자가 먼저 일정을 취소(사유 필수, `SCHEDULE_CANCELLED`, 예약 알림 취소)하고, 고친 뒤 새로 배치합니다.

시연 범위에 **넣습니다** (2026-11-06). 일정 계약은 contracts §3.4에서 합의됐고(API·화면 유수환, 테이블 신예림), 화면은 일정 API에 연결됐습니다 (2026-11-10).

화면 동작 (`/schedule`): 감사관별 열에 확정 칸을 한국 시간(KST)으로 그리고, 날짜 탭은 확정 일정이 있는 날 + 오늘입니다. 오른쪽 "감사 대기 · 일정 미배치" 목록에서 건을 고르면 기본 감사관은 요청한 감사관(번호 앞글자)이고, 시작 시각·길이(10/20/30/60분)를 정해 확정합니다. 같은 감사관 칸과 겹치면 화면이 미리 알려 주고 서버가 409로 다시 막습니다. Action Item 칸을 누르면 사유를 적고 취소합니다. 배치·취소 버튼은 시연용 역할 전환에서 `서지우 / SCHEDULER`일 때만 보입니다. MOCK 모드에서는 브라우저 메모리 일정과 MOCK 전용 감사 대기 2건(A-04, B-01)을 씁니다.

**Audit Trail**: `SCHEDULE_CONFIRMED`, `NOTIFICATION_SENT` (취소 시 `SCHEDULE_CANCELLED`)

### 장면 6. Front Room — 문서 열기와 결과 표시 · 유수환 (Release Gate: 신예림)

> 2026-11-11: Front Room "문서 제시 (감사 대기 건)" 탭은 위에 필터(감사관 · 담당자 · Action Item 검색), 아래에 **감사 대기 건만** 표(번호 · 담당자 · Action Item · 📄)로 보여 줍니다. 📄 한 번 클릭 = 오른쪽에 그 건의 제출 문서 미리보기(첫 문서 자동, 탭으로 전환), 두 번 클릭 = 제출 문서 내려받기. 둘 다 서버 '문서 제시' API를 거쳐 Release Gate 판정과 제시 기록이 남습니다. 결과 기록(대응 중·Pass·Fail)은 오른쪽 아래. MOCK 모드에서는 PDF가 열리지 않습니다(`?api=real`).
>
> 2026-11-13 화면 피드백(유수환): 탭 이름은 **"감사 대기"**, 왼쪽 표 제목은 **"제시한 증빙"**. 왼쪽 표를 좁히고 PDF를 크게, PDF 썸네일 칸은 처음에 접힘(브라우저 PDF 뷰어 ☰로 다시 열림), 이 탭에서는 하단 Room 현황을 숨김. 결과 기록은 **Pass·Fail 두 버튼만** — 누르면 시각·사람·결과가 보이고 잠기며, 바꾸려면 [수정]을 눌러 다시 고릅니다(기록은 새 줄로 쌓임). 화면에서 '대응 중' 버튼과 메모 칸은 뺐습니다(API 값 `IN_FRONT_ROOM`·`memo`는 그대로).

감독관이 직접 열지 않고, **담당자·책임자·관련인이 Front Room에서 PDF를 열어 보여줍니다.** 감독관에게 보여주는 것도 외부 공개이므로 '문서 제시' API가 Release Gate를 거칩니다 (contracts §0-9·§5-G, 합의 P7).

1. 담당자 김도윤이 A-01의 DOC-036을 "열기" → 그 순간 Release Gate 판정 → 공개 승인됨 → PDF가 열리고, Front Room 결과가 **감사 중**(`IN_FRONT_ROOM`)으로 기록됩니다.
2. 시연 포인트 — **미승인 문서는 열리지 않음**: 같은 A-01에 제출됐지만 아직 공개 승인을 받지 않은 **DOC-037**을 열려고 하면 `NOT_APPROVED`로 막힙니다 (403, 화면은 "공개 승인되지 않은 문서"로 안내). 이후 최현우가 DOC-037을 공개 승인하면 열립니다.
   - DOC-023처럼 그 Action Item에 **제출되지 않은 문서**는 Release Gate 전에 `NOT_SUBMITTED_EVIDENCE`로 막히므로, 미승인 시연에는 쓰지 않습니다 ([release-gate.md §6](release-gate.md#6-front-room-문서-제시-api-contracts-5-g)).
3. 결과를 표시합니다: `Pass` / `Fail` (합의 P8, 이력으로 쌓임 — 2026-11-13부터 화면에서 `감사 중`(대응 중) 버튼은 없고, 한 번 기록하면 [수정]으로만 다시 고름). Action Item 상태는 `AUDIT_READY` 그대로입니다.
4. 감독관이 "Protocol 원자료도 보여주세요"라고 하면 Scribe가 **새 감사 요청 → 새 Action Item**으로 등록합니다.

Fail 이후 Major / Minor Impact 분류(Quality Issue)는 이번 범위 밖입니다.

**Audit Trail**: `RELEASE_GATE_EVALUATED`, `DOCUMENT_PRESENTED`, `FRONT_ROOM_RESULT_RECORDED`, `ACCESS_DENIED`(DOC-037 첫 시도)

### 장면 7. 감사 종료와 ZIP Export (단계 10~12) · 유수환 (Release Gate: 신예림)

1. QA Head 최현우가 감사를 종료합니다. 미완료(감사 대기가 아닌 Action Item, 열린 Error Ticket)가 있으면 목록을 보여 주고 사유를 받아 종료합니다 (contracts §3.5). 시연 포인트 — **감사 종료 ≠ 공개 승인**: 종료해도 미승인 문서는 나가지 않습니다. 종료 뒤에도 조회·ZIP·공개 승인 무효화는 됩니다.
2. ZIP 다운로드를 요청하면 **그 순간** Release Gate가 다시 판정합니다.
   - 포함: DOC-036, DOC-037 (장면 4·6에서 공개 승인됨)
   - 제외: 공개 승인이 없는 나머지 증빙 → `excluded[]`에 `NOT_APPROVED`
3. 시연 포인트 — **승인 무효화**: QA가 DOC-037 공개 승인을 무효화한 뒤 다시 내려받으면 DOC-037이 빠집니다 (`APPROVAL_REVOKED`).

**Audit Trail**: `AUDIT_SESSION_CLOSED`, `EXPORT_REQUESTED`, `RELEASE_GATE_EVALUATED`, `EXPORT_COMPLETED`, `RELEASE_APPROVAL_REVOKED`

ZIP 내부 구성은 contracts §9에서 **TBD**입니다.

---

## 4. Action Item 추출 테스트 케이스

Action Item 추출 모듈(유수환)의 테스트 입력과 기대값입니다. **범위 칸은 요청문에 적힌 값만** 채웁니다 (추측하지 않음, contracts §3.1의 DRAFT NULL = 미확인).

| ID | 요청문 | 기대 Action Item 수 | 기대 증빙 유형 (순서대로) | 기대 범위 (제품 / Lot / 변경) |
|---|---|:---:|---|---|
| X1 | M1 (장면 1) | 3 | `VALIDATION` · `STABILITY` · `DEVIATION` | null / null / CHG-2507 |
| X2 | [요청] P-01 Lot L-2507의 Stability 원자료와 결과표를 보여주세요. | 1 | `STABILITY` | P-01 / L-2507 / null |
| X3 | [요청] DEV-2507-03 조사 기록과 CAPA 효과성 확인 근거를 주세요. | 2 | `DEVIATION` · `CAPA` (조사 기록과 CAPA 효과성 확인 근거는 독립 요구사항 2건 — 2026-11-14 결정, ADR-017. 이전: 1건, 2건도 허용) | null / null / null (두 건 모두) |
| X4 | [요청] CHG-2507 변경 승인 기록과 변경 전후 규격을 보여주세요. | 1 | `CHANGE_CONTROL` | null / null / CHG-2507 |
| X6 | [요청] CHG-2507 변경 승인 기록과 Validation Report를 함께 보여주세요. | 2 | `CHANGE_CONTROL` · `VALIDATION` (부서가 달라 분리, 제안 P2) | null / null / CHG-2507 (두 건 모두) |
| X5 | [요청] 오후 일정은 3시에 마무리할까요? | 0 | — (문서 요청 아님 → 추출 없음, 필요하면 직접 추가) | — |

- X3처럼 문서번호(DEV-2507-03)만 있고 제품·Lot·변경번호가 없으면 범위는 비워 둡니다. 확인 화면에서 사용자가 채웁니다.
- 제목·설명 문구는 정확히 맞추지 않습니다. 개수·증빙 유형·범위만 비교합니다.
- X5: 현재 프론트 MOCK은 증빙 유형이 빈 DRAFT 1건을 만듭니다. 실제 추출 모듈 기준(0건)에 맞춰 MOCK을 고칠 예정입니다.

---

## 5. 평가용 시나리오 (10개 · Action Item 15개)

데이터: [`tests/e2e/scenarios.json`](../tests/e2e/scenarios.json) · 라벨 대조 테스트: [`tests/e2e/test_scenarios_data.py`](../tests/e2e/test_scenarios_data.py) · 상태: **초안** (관련성 라벨은 최윤지, 규칙 기대값은 신예림 확인 전)

### 5.1 왜 Gold Set과 따로 두는가

| | Gold Set (48, 최윤지) | 평가용 시나리오 (이 절) |
|---|---|---|
| 단위 | 질문 1개 → 관련 문서 | **감사 요청 1개 → Action Item → 검색 → 검증** |
| 범위 필터 | 질의마다 `metadata_filters`로 직접 지정 | Action Item의 **확정 범위**(contracts §3.1)에서 나옴 |
| 재는 것 | 검색 구성별 관련성 (E0/E1/E2) | 단계가 이어졌을 때의 결과: 추출 오류가 검색에 미치는 영향, 함정을 어느 방어선이 막는지 |

실제 시스템에서 검색을 일으키는 입력은 질문이 아니라 Action Item입니다 (contracts §5-A: `action_item_id` + `query_text`, 범위는 Action Item에서 읽음). 그래서 Gold Set만으로는 "요청 → Action Item → 검색" 연결을 잴 수 없어 이 시나리오를 둡니다. **Gold Set을 대체하지 않습니다.**

### 5.2 왜 10개인가

- **시연 1개(S1) + 평가 9개.** 시연은 한 흐름이 길어야 하고, 평가는 조건이 다양해야 해서 나눴습니다.
- Action Item 15개로 아래 조건을 **각각 1회 이상** 덮습니다. 이보다 늘리면 같은 문서 묶음(109건 중 시나리오 핵심 약 30건)을 반복하게 되고, 줄이면 조건이 빠집니다.
  - Action Item 유형: 변경관리 · Validation · Stability · Deviation·CAPA · MBR · SOP · CoA
  - 범위 확정 방식: 3칸 모두 값 / 일부 '제한 없음' / 3칸 모두 '제한 없음' / 맞는 문서 없음
  - 함정 방어선: 범위 필터 · Rule Engine(4개 코드) · 검색 순위만
  - 요청 형태: 요청 1개 → AI 1·2·3개, 식별자만 있는 요청, 문서 요청이 아닌 문장(추출 케이스 X5)
- 15건은 **통계적 비교용이 아닙니다.** 검색 구성 간 수치 비교는 Gold Set(48)으로 하고, 시나리오는 단계 연결 확인과 오류 사례 발견에 씁니다.

### 5.3 dev / test 나누기 (Gold Set과 같은 원칙)

- **dev 6개(S1~S6)**: 프롬프트·질의 생성·규칙을 고치면서 봐도 됩니다.
- **test 4개(S7~S10)**: 고칠 때 보지 않고 마지막에 한 번 잽니다. Gold Set holdout 문서 묶음(DEV-2510·2514·2515, MBR 실행 기록, SOP 버전)을 주로 씁니다.
- 시나리오 요청문은 Gold Set holdout 질의를 그대로 쓰지 않습니다 (테스트로 확인).

### 5.4 시나리오 목록과 방어선

함정 문서마다 **어느 방어선이 막아야 하는지**를 확정 범위 기준으로 계산했습니다. (`–` = 제한 없음)

| ID | 구분 | 요청 요지 | 확정 범위 | 정답 | 범위 필터로 빠짐 | Rule Engine이 막음 | 검색 순위로만 구분 |
|---|---|---|---|:---:|---|---|---|
| S1-AI-01 | dev·시연 | Validation | P-01/L-2507/CHG-2507 | 2 | 038, 047 | 039 버전, 040 미승인, 041 누락, 099 제한 | — |
| S1-AI-02 | dev·시연 | Stability | P-01/L-2507/CHG-2507 | 2 | 059, 069 | 060 미승인 | — |
| S1-AI-03 | dev·시연 | Deviation | P-01/L-2507/CHG-2507 | 3 | 076, 089, 090 | 074 미승인, 075 제한, 078 누락 | — |
| S2 | dev | 변경 승인·영향평가 | –/–/CHG-2507 | 2 | 026, 035 | 034 미승인, 025 누락, 012 제한 | — |
| S3 | dev | Stability 원자료 | P-01/L-2507/– | 2 | 059, 069 | 060 미승인 | — |
| S4 | dev | DEV-2507-03 + CAPA (식별자만) | –/–/– | 2 | — | 074, 075, 078 | **076, 089, 090** (다른 Lot·제품), 077 |
| S5 | dev | VP-0412 최신본 + VR-0412 | P-01/L-2507/CHG-2507 | 2 | 038, 047 | 039 버전, 040 미승인, 041 누락 | — |
| S6-A | dev | CoA | P-01/L-2507/CHG-2507 | 1 | 095 | 099 제한 | — |
| S6-B | dev | MBR 발췌 | P-01/L-2507/CHG-2507 | 1 | 092 | — | — |
| S7 | test | DEV-2510 + 후속 CAPA | P-01/L-2507/– | 2 | — | — | 073, 077 (다른 사건 CAPA) |
| S8-A | test | DEV-2514 + CAPA | P-01/L-2507/– | 2 | 076, 089 | — | 084, 103 (옆 사건) |
| S8-B | test | DEV-2515 + CAPA | P-01/L-2507/– | 2 | — | — | 083, 102, 067, 070 |
| S9-A | test | MBR Master·단계 기록 | P-01/L-2507/– | 3 | 092 | — | — |
| S9-B | test | 변경관리 SOP 현재 유효본 | P-01/L-2507/– | 1 | — | 001 구버전 (SOP는 '공통'이라 필터 통과) | — |
| S10 | test | P-02 L-2507 Stability (근거 없음) | P-02/L-2507/– | **0** | 058, 056, 057 | — | — |

**기계가 읽는 기대 판정**: `scenarios.json`의 각 Action Item에 `expected_verdicts`가 있습니다. 함정 문서마다 `search`(`excluded` = 검색 결과에 나오면 안 됨 / `included`)와 `rule`(제출 시 Rule Engine이 내야 할 BLOCKING 코드, 빈 목록 = 통과)을 **그 시나리오의 확정 범위 기준**으로 적었습니다. xlsx 기대 코드는 메인 범위 기준이라 범위가 다른 시나리오에서는 이 칸을 기준으로 평가합니다 (검색 평가: 최윤지, 규칙 평가: 신예림). 값은 `test_expected_verdicts_match_xlsx`가 xlsx와 대조합니다.

**발견한 점 (S4)**: 범위를 3칸 모두 '제한 없음'으로 확정하면, 다른 Lot·제품 문서(xlsx 기대 코드 `SCOPE_MISMATCH`)를 **범위 필터도 Rule Engine도 막지 못합니다.** 둘 다 Action Item의 같은 범위 칸을 쓰기 때문입니다 (contracts §3.1). 이 경우 남은 방어선은 검색 순위와 사람 판단뿐입니다. → 확인 화면에서 범위를 모두 비우고 확정할 때 경고를 보여줄지 검토합니다 (§8).

### 5.5 단계별로 재는 것

| 단계 | 지표 | 기준 (초안) | 담당 |
|---|---|---|---|
| 추출 | Action Item 개수·증빙 유형·추출 범위 일치 | 케이스별 일치/불일치 (§4 X1~X5 + 시나리오 요청문) | 유수환 |
| 검색 | 정답 문서 Recall@5 | 측정 후 정함 | 최윤지 |
| 검색 | "범위 필터로 빠짐" 문서가 결과에 나온 수 | **0이어야 함** | 최윤지 |
| 검색 | "검색 순위로만 구분" 문서가 정답보다 위에 온 수 | 측정 후 정함 | 최윤지 |
| 검색 | S10에서 빈 결과를 돌려주는지 | 빈 `hits` (오류 아님, contracts §5-A) | 최윤지 |
| 검증 | "Rule Engine이 막음" 문서를 선택했을 때 기대 코드가 나오는지 | 전부 일치 | 신예림 |
| 공개 | ZIP에 공개 승인 문서만 들어가는지 | 미승인 0건 | 유수환 · 신예림 |
| 공개 | Front Room에서 공개 승인 안 된 문서가 열리는지 | **0건이어야 함** | 유수환 · 신예림 |

수치는 실제로 측정한 값만, 날짜·모델·데이터 조건과 함께 적습니다 (CLAUDE.md §12). 현재는 **모두 미측정**입니다.

---

## 6. 시뮬레이션 실행 방법 (제안)

### 6.1 필요한가 — **필요합니다. 다만 지금은 데이터만, 실행기는 검색 모듈이 생긴 뒤에.**

| 이유 | 설명 |
|---|---|
| 단계 연결은 모듈별 테스트로 안 보임 | 추출이 Lot을 놓치면 → 범위가 비고 → 다른 Lot 문서가 검색에 섞이는 식의 **오류 전파**는 이어서 돌려야 보입니다 (S4가 예). |
| 방어선이 실제로 겹쳐 작동하는지 | "검색이 함정을 올려도 Rule Engine이 막는다"는 이 서비스의 핵심 주장을 숫자로 보여줄 수 있습니다. |
| 시연 리허설 | 발표 전에 같은 결과가 나오는지 반복 확인할 수 있습니다. |

지금 실행기를 만들지 않는 이유: main에 검색 모듈과 API가 아직 없어서, 지금 만들면 가짜 부품만 연결한 코드가 됩니다 (CLAUDE.md §11). 시나리오 데이터와 라벨 대조 테스트는 지금도 바로 쓸 수 있습니다 — 최윤지는 검색 함수만 있으면 §5.5 검색 지표를 Action Item 단위로 잴 수 있습니다.

### 6.2 두 가지 실행 방식

```
(A) 단계별 정답 주입 — 모듈마다 따로 채점
    요청문 ─▶ [추출] ─채점          정답 Action Item ─▶ [검색] ─채점          정답·함정 선택 ─▶ [Rule Engine] ─채점
                                   (scenarios.json의 확정 범위)

(B) 이어서 실행 — 오류가 다음 단계에 미치는 영향
    요청문 ─▶ [추출] ─▶ 확정(정책) ─▶ [검색] ─▶ 증빙 선택(정책) ─▶ [Rule Engine] ─▶ QA·공개 ─▶ [ZIP] ─채점
```

- (A)로 각 모듈의 성능을 따로 보고, (B)와의 차이로 단계 사이 오류 전파를 봅니다.
- CI에서는 실제 LLM을 부르지 않으므로 (A)의 추출 단계는 가짜 LLM, (B)는 로컬에서만 실제 LLM으로 돌립니다 (docs/ci-design.md).

### 6.3 사람 역할 흉내 (정책)

사람이 하는 두 지점(범위 확정, 증빙 선택)은 정책을 바꿔 가며 돌립니다.

| 지점 | 정책 | 보려는 것 |
|---|---|---|
| 범위 확정 | `정답 입력`: scenarios.json의 확정 범위 / `그대로 확정`: 추출된 값만 두고 나머지는 '제한 없음' | 사용자가 범위를 안 채우면 얼마나 위험해지는지 |
| 증빙 선택 | `정답만`: 정답 문서만 선택 / `상위 그대로`: 검색 상위 N건을 모두 선택 | `상위 그대로`에서 함정이 Rule Engine에 **모두 막히는지** — 서비스 핵심 주장 |

### 6.4 단계적 도입 (안)

| 시점 | 할 일 | 담당 |
|---|---|---|
| 지금 | 시나리오 데이터 + 라벨 대조 테스트 (이 PR) | 유수환 |
| 지금 | 추출 단계 (A) 평가: `backend/scripts/evaluate_extraction.py` | 유수환 |
| 검색 함수가 main에 생기면 | 검색 단계 (A) 평가 — scenarios.json의 확정 범위로 Action Item을 만들어 호출 | 최윤지 (데이터 제공: 유수환) |
| 검색·증빙 API가 생기면 | (B) 실행기 `tests/e2e/` — 정책 조합별 결과표 | 유수환 |

---

## 7. 구현 상태 (main `0fc7de2` 기준, 2026-11-10)

> 아래는 **코드 존재 여부**이며, 시연 흐름 전체가 연결된 것은 아닙니다. 프론트 기본값은 Mock이고, `?api=real`로 실제 API를 부릅니다 (#89).

| 장면 | 필요한 기능 | 담당 | 상태 |
|---|---|---|---|
| 1 | Front Room 화면 (요청 등록·DRAFT 확인·범위 칸), 시연용 역할 전환 | 유수환 | 화면 병합됨 (#20·#46·#78) · `?api=real`로 실제 API 모드 전환 가능 (#89) · 역할 전환 시 이전 조회·후보 초기화, Back Room `?item=` 링크는 이 세션 건만 (#134) |
| 1 | 등록한 감사 요청 목록 (`GET /audit-requests`), 실제 API 모드 대화에 저장된 요청 표시 | 유수환 | 병합됨 (#135) · 등록하지 않은 대화 메모의 서버 저장은 미구현 (테이블 필요, §9 TBD) |
| 전체 | 시연 감사 세션 시드 | 유수환 | 병합됨 (#89) |
| 1 | Action Item 추출 (GPT-4o-mini) | 유수환 | 병합됨 (#40) · 실제 LLM 정확도 미측정 |
| 1 | 감사 요청 등록 API (원문 → 추출 → DRAFT) | 유수환 | 병합됨 (#85) |
| 1 | Action Item API (목록·수정·확정·수동 추가), 자동 배정, `needs_reassignment`, ASSIGNED부터 담당자·책임자 필수(DB CHECK) | 유수환 · 신예림 (CHECK) | 병합됨 (#81·#82·#93) · 담당자 변경·재배정 병합됨 (#109·#118) · ADMIN 업무 행동 403·감사 종료 뒤 수정·수동 추가·담당자 변경 409 (#133) |
| 1 | 인원 등록표 DB + 시연 인원 9명 시드 | 신예림 (DB) · 유수환 (데이터) | 병합됨 (#67·#72) · 관리자 API는 MVP 제외 |
| 전체 | 공통 요청 주체 확인 (미등록·비활성·역할 불일치 403) | 신예림 | 모든 API에 연결됨 (#88) |
| 2 | 파싱·색인·검색 (`POST /api/v1/search`) | 최윤지 | 병합됨 (#55·#75·#83·#87·#91), 실제 HTTP E2E 17/17 (#94) |
| 2 | 검색 패널, 미리 검사 배지 | 최윤지 (화면) · 신예림 (미리 검사 API) | 병합됨 (#56·#74·#80) |
| 2~3 | 증빙 선택·제출, Rule Engine, Context Checker, Error Ticket, 증빙·오류·QA 화면 | 신예림 | 모듈·API·화면 병합됨 (#33·#41 등) · 화면은 MOCK |
| 4 | 책임자 review(`qa-decision`), 공개 승인·무효화, Release Gate | 신예림 | 병합됨 · 최소 역할 검사 병합됨 (#98: 검토 결정은 그 건의 책임자만, 공개 승인·무효화는 QA만) · P6 용어 확정은 최윤지 확인 대기 · 반려 사유 선택은 제안 단계 |
| 1·5 | 감사관 명단·`display_no`·`status_changed_at`·`ACTION_ITEM_STATUS_CHANGED` | 신예림 (DB·상태 머신) · 유수환 (번호 API) | 병합됨 (#97·#100·#101·#103) · 감사관 필수 NOT NULL (#111) |
| 5 | Ready & Schedule 화면·API | 유수환 (테이블 신예림) | 테이블·겹침 제약 병합됨 (#100) · 배치·취소·조회 API와 고정 일정·휴식 시드 병합됨 · 화면 API 연결 병합됨 (#124) |
| 5 | 30분·10분 전 알림 엔진, 독립 Runner | 최윤지 | 병합됨 (#59·#84) · Mock 일정 |
| 6 | '문서 제시' API, Front Room 제시 화면 | 신예림 (API) · 유수환 (화면) | 병합됨 (#63·#68) |
| 6 | Front Room 결과 기록·조회 (`감사 중`/Pass/Fail) | 신예림 (테이블) · 유수환 (API) | 병합됨 (#69·#129) |
| 7 | 감사 종료(미완료 확인), ZIP Export | 신예림 (종료 API) · 유수환 (화면·ZIP) | 병합됨 (#107·#125·#128, ZIP 구성 §7-10 합의) · 종료 E2E (#131) · ZIP 폴더 연결 조건은 11/12 회의 안건 |
| 전체 | Audit Trail 기록·조회 | 신예림 | 병합됨 (#6·#43) |
| 전체 | 백엔드 통합 검증 (실제 API·DB E2E) | 최윤지 | 2026-11-10 pytest 752 passed, 주요 흐름 정상 · ADMIN 권한 결함 1건(HIGH) → #133 수정, **재검증 대기** |

## 8. 열린 질문

| 질문 | 관련 담당 |
|---|---|
| P6: `QA_REVIEW` 결정자(책임자)와 용어 "책임자 검토" (contracts §9) | 최윤지 확인 대기 |
| 검토 흐름 최종안 (책임자 확인 · QA 최종 검토 단계 이름, `OTHER` 티켓의 `created_stage`) | 전원 |
| 평가용 시나리오 라벨 검토 — 관련성(정답·참고·순위 함정)은 최윤지, 규칙 기대값은 신예림 | 최윤지, 신예림 |
| 범위를 3칸 모두 '제한 없음'으로 확정할 때 경고할지 (§5.4 S4) | 유수환 (화면), 신예림 (상태 머신) |
| 시나리오 검색 질의(`query_text`)를 Action Item 제목·설명에서 어떻게 만들지 (contracts §5-A, 최윤지 자율) | 최윤지 |

해결됨 (2026-11-05): 부서 매핑 기준과 CoA 증빙 코드는 [master-data.md](master-data.md)에서 확정됐습니다 (`VALIDATION`→Validation 부서, `COA`→생산).

해결됨 (2026-11-06): 담당자·책임자·Front Room 열기·결과 표시·역할 값(P1~P5·P7~P9), 인원 등록표 DB 전환, 역할 전환 방식(시연용 선택, #78), 장면 5를 시연에 넣는 것, 장면 2 함정 연출(배지를 무시하고 제출 → 서버가 막음), 감사관 명단·번호·상태 이벤트·일정·종료 조건(#90).
