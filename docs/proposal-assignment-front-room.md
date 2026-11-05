# 제안: 담당자·책임자 배정과 Front Room 문서 열기

제안: 유수환 · 상태: **PROPOSED (합의 전)** · 작성일: 2026-11-05

> 이 문서는 **계약 변경 제안**입니다. [contracts.md](contracts.md)는 아직 바꾸지 않았습니다.
> 항목별로 관련 담당자와 합의하면, 합의한 항목만 같은 PR에서 contracts.md·관련 문서에 옮기고 이 문서의 상태를 갱신합니다 (CLAUDE.md §7·§13).

---

## 0. 배경 — 현업 업무 흐름 확인 (2026-11-05, 유수환)

| 질문 | 확인한 내용 |
|---|---|
| Action Item 하나가 여러 부서에 배정되는가 | **부서 1개 · 담당자 1명**에게 배정합니다. 증빙이 여러 부서에 걸치면 Action Item을 **나눕니다.** |
| 부서 승인 단계가 따로 있는가 | 없습니다. 담당자가 증빙을 제출하면 **책임자 1명**이 문서를 review하고, 통과하면 **감사 대기**(`AUDIT_READY`)로 갑니다. |
| 책임자는 어떻게 정하는가 | 인원을 등록할 때 담당자마다 책임자를 정해 둡니다. 담당자가 정해지면 책임자도 함께 정해집니다. 책임자는 **QA 소속 또는 관련 담당자**입니다. |
| 담당자가 잘못 배정되면 | 자동 배정한 뒤, 담당자가 아니면 **그 담당자가 변경**합니다. |
| 감독관은 문서를 어떻게 보는가 | 감독관이 직접 열지 않습니다. **Front Room에서 담당자·책임자·관련인이 PDF를 열어 보여줍니다.** |
| 감사 대기 이후 | 일정 담당자가 일정을 잡습니다. Front Room에서는 **대응 중 / Pass / Fail을 표시**합니다. 추가 자료 요청은 **새 Action Item**으로 엽니다. |
| 범위 밖 | Fail 이후 QA의 Major / Minor Impact 분류(Quality Issue)는 이번 범위에서 **제외**합니다. |

## 1. 합친 흐름

```
[Front Room]  요청 ─▶ 추출(LLM) ─▶ 부서가 다르면 Action Item 분리 (P2) ─▶ 사용자 확인
                                                                     │
              인원 등록표로 자동 배정: 부서 1 · 담당자 1 · 책임자 1 (P1·P3·P4)
                                    │  담당자가 아니면 → 담당자가 변경 (P5)
[Back Room]   증빙 선택 ─▶ 제출 ─▶ Rule Engine(자동, 기존) ─▶ 책임자 review (P6) ─▶ AUDIT_READY
                                                                 │ 책임자가 QA면 같은 화면에서 공개 승인 (P7)
                                                                 │ 책임자가 QA가 아니면 QA가 공개 승인만 추가 (P7)
[Schedule]    일정 담당자가 시간 배치 (기존 Ready & Schedule, TBD)
[Front Room]  "열기" ─▶ Release Gate ─▶ 공개 승인된 문서만 열림 (P7)
              결과 표시: 대응 중 → Pass / Fail (P8) · 추가 요청 → 새 Action Item
```

상태 머신(신예림)의 상태 값과 전이는 **바꾸지 않습니다.** 새로 필요한 것은 Action Item의 사람 칸(담당자·책임자), 인원 등록표, 서버 권한 확인, Audit 이벤트 몇 개입니다.

---

## 2. 제안 항목

### P1. Action Item 1개 = 부서 1개

| | |
|---|---|
| 바꾸는 것 | contracts §3.1 `department_codes`: **배열은 유지하고, 부서 매핑 이후(`ASSIGNED`부터) 항상 1개** |
| 이유 | 배열을 단일 값으로 바꾸면 이미 이 필드를 받는 검색(§5-A 입력, 받기만 함)과 DB가 바뀝니다. 길이만 제한하면 기존 코드가 그대로 동작합니다. |
| 확인 방법 | 부서 매핑 모듈(유수환)이 1개만 저장. DB CHECK 제약을 둘지는 신예림 자율 |
| 관련 | 신예림 (DB·상태 머신), 최윤지 (검색 입력 — 영향 없음 확인) |

### P2. 부서가 다른 증빙은 Action Item을 나눔

| | |
|---|---|
| 규칙 | Action Item 하나의 `evidence_type_codes`는 [master-data §3](master-data.md#3-부서-매핑--departments_forevidence_codes) `departments_for()` 결과가 **부서 1개**여야 합니다. |
| 나누는 시점 | **추출 직후, DRAFT 단계**에서 Python 규칙이 나눕니다. 사용자는 확인 화면에서 이미 나뉜 카드를 봅니다. (지금 계약은 "확인 후 부서 매핑"이라, 확인 뒤에 나누면 사용자가 확인하지 않은 Action Item이 생깁니다.) |
| 확인 화면에서 다른 부서 코드를 추가하면 | 저장을 거부하고 "새 Action Item으로 추가"를 안내합니다 (422). |
| 예 | `[VALIDATION, CHANGE_CONTROL]` → `[VALIDATION]`(Validation 부서) + `[CHANGE_CONTROL]`(QA) 2건. `[DEVIATION, CAPA]`는 둘 다 QA라 1건 그대로 |
| 관련 | 유수환 (추출·부서 매핑). contracts §3.1에 규칙 한 줄 추가 |

### P3. Action Item에 담당자·책임자 칸 추가

| 필드 | 타입 | 설명 |
|---|---|---|
| `assignee_id` | string \| null | 담당자. `ASSIGNED`부터 필수 |
| `reviewer_id` | string \| null | 책임자. `ASSIGNED`부터 필수. 담당자의 등록된 책임자 (P4) |

- 값 형식은 ActorContext `actor_id`와 같습니다.
- 관련: 신예림 (DB 모델·마이그레이션, 상태 머신), 최윤지 (영향 없음 예상), 유수환 (배정 모듈·화면)

### P4. 인원 등록표 (마스터 데이터에 추가)

내용은 유수환, 형식은 신예림과 합의합니다 (마스터 데이터 형식 합의와 같은 방식).

| 필드 | 설명 |
|---|---|
| `person_id` | `actor_id`와 같은 값 |
| `name` | 화면 표시 이름 |
| `department_code` | `QA` · `VALIDATION` · `PRODUCTION` |
| `roles` | P9의 역할 값 (여러 개 가능) |
| `reviewer_id` | 이 사람이 담당자일 때의 책임자 |
| `backup_id` | 부재 시 대신할 사람 (선택) |

**기본 담당자 표**: 증빙 유형 코드 → 기본 담당자 1명. 부서는 [master-data §3](master-data.md#3-부서-매핑--departments_forevidence_codes)로 정하고, 그 부서 안에서 기본 담당자를 고릅니다 (기획 PPT의 "담당 매트릭스").

규칙:
- 책임자 ≠ 담당자 (자기 검토 금지). 등록표 검사에서 막습니다.
- 책임자는 `REVIEWER` 역할을 가진 사람입니다. 소속은 QA 또는 관련 부서 모두 가능합니다.
- 합성 데이터의 인원은 가상 인물입니다 (SIMULATION).

### P5. 담당자 변경

| | |
|---|---|
| 누가 | **현재 담당자 본인** (서버에서 `actor_id == assignee_id` 확인). 다른 부서로 넘기는 경우는 TBD (§4) |
| 언제 | `ASSIGNED`, `COLLECTING`에서만. 제출(`SUBMITTED`) 이후에는 변경할 수 없습니다. |
| 책임자 | 새 담당자의 등록된 책임자로 **자동으로 바뀝니다.** |
| 기록 | 새 이벤트 `ASSIGNEE_CHANGED` — payload: 이전·새 담당자, 이전·새 책임자, 사유 |
| 관련 | 유수환 (API·화면), 신예림 (Audit Trail 이벤트 이름 등록) |

### P6. 책임자 review = 기존 `QA_REVIEW`

| | |
|---|---|
| 상태 값 | 바꾸지 않습니다. `SUBMITTED → QA_REVIEW → AUDIT_READY`, 그 사이 Rule Engine 자동 검사도 그대로입니다. |
| 바꾸는 것 | ① `QA_REVIEW`에서 승인·반려하는 사람은 **그 Action Item의 `reviewer_id`** 입니다 (서버 확인). ② 용어집의 "QA Review" 정의를 "**책임자 검토**"로 고칩니다. |
| 이유 | 감사 **후** Fail 분류(Major/Minor)를 "QA review"라고 부르는 경우가 있어 이름이 겹칩니다. 그 단계는 이번 범위 밖입니다. |
| 관련 | 신예림 (상태 머신 권한 확인, `qa-decision` API), 전원 (용어집) |

### P7. Front Room "열기"는 공개 승인된 문서만 — 공개 승인은 QA

Front Room에서 PDF를 띄워 감독관에게 보여주는 것은 **외부 공개 경로**입니다. contracts §0-9(CONFIRMED)에 따라 Release Gate를 거칩니다.

| | |
|---|---|
| 열기 | "열기"를 누를 때마다 `evaluate_release_gate(candidates=[DocRef])`를 호출하고, `allowed`인 문서만 엽니다. 이전 판정을 재사용하지 않습니다 (§5-C와 같은 원칙). |
| 공개 승인 권한 | **QA 역할만** 공개 승인합니다 ([release-gate.md §4](release-gate.md#4-아직-정하지-않은-것-tbd--미구현)의 "승인자 역할 확인 TBD"를 이 값으로 제안). |
| 책임자가 QA일 때 | 책임자 review 화면에서 승인과 함께 공개 승인도 합니다. API는 두 번(`qa-decision`, `release-approvals`) 호출하고 이벤트도 따로 남습니다. 사용자에게는 한 번의 작업으로 보입니다. |
| 책임자가 QA가 아닐 때 | 책임자가 review를 승인한 뒤, QA가 **공개 승인만** 추가로 합니다. |
| 기록 | 새 이벤트 `DOCUMENT_PRESENTED` — Front Room에서 감독관에게 보여준 문서(DocRef), Action Item, 보여준 사람. 열람(`DOCUMENT_VIEWED`)과 구분합니다. 나중에 "감사관에게 보여준 문서" 목록과 ZIP 보관에 씁니다. |
| 바뀌지 않는 것 | `AUDIT_READY ≠ APPROVED_FOR_RELEASE` (CONFIRMED) 그대로입니다. |
| 관련 | 신예림 (Release Gate·승인자 역할·Audit 이벤트), 유수환 (Front Room 화면) |

### P8. Front Room 결과 표시

| | |
|---|---|
| 값 | `IN_FRONT_ROOM`(대응 중) · `PASS` · `FAIL` |
| 저장 | Action Item 상태(`AUDIT_READY`)는 **그대로 두고**, 결과를 따로 기록합니다. 상태 머신을 바꾸지 않습니다. |
| 기록 | 새 이벤트 `FRONT_ROOM_RESULT_RECORDED` — payload: 결과, 기록자, 메모 |
| 추가 자료 요청 | 결과 값이 아니라 Front Room에서 **새 감사 요청 → 새 Action Item**으로 처리합니다. 원래 요청과 연결할지는 TBD (§4) |
| 범위 밖 | `FAIL` 이후 Quality Issue · Major/Minor 분류 |
| 관련 | 유수환 (Front Room·Command Center 화면, API), 신예림 (Audit 이벤트 이름 등록) |

### P9. 역할 값 (ActorContext `role`) — P5~P7의 서버 확인에 필요

contracts §1·§9에서 TBD인 역할 값 목록을 제안합니다. 지금 API는 헤더로 역할을 받고 검증하지 않습니다 ([api.md §5](api.md#5-요청-주체-mock)).

| 값 | 역할 | 주로 하는 일 |
|---|---|---|
| `SCRIBE` | Scribe | 감사 요청 등록 |
| `BACK_ROOM_LEAD` | Back Room Lead | 배정 현황 관리 |
| `ASSIGNEE` | 담당자 | 증빙 선택·제출, 담당자 변경 |
| `REVIEWER` | 책임자 | 책임자 review |
| `QA` | QA | 공개 승인·무효화 |
| `SCHEDULER` | 일정 담당자 | 일정 배치 |
| `QA_HEAD` | QA Head | 감사 종료 |

한 사람이 여러 역할을 가질 수 있습니다 (예: QA 소속 책임자 = `REVIEWER` + `QA`). 로그인이 없으므로 시연에서는 역할 전환 UI로 "누구로 보고 있는지"를 고릅니다 (방식 TBD).

---

## 3. 영향 범위

| 담당 | 바뀌는 것 | 변경 크기 |
|---|---|---|
| 유수환 | 추출 후 부서별 분리(P2), 기본 담당자 배정·담당자 변경 API(P3~P5), 인원 등록표 내용(P4), Front Room 열기·결과 표시 화면(P7·P8) | 중 |
| 신예림 | Action Item에 `assignee_id`·`reviewer_id`(P3, 마이그레이션), `qa-decision`에 책임자 확인(P6), 공개 승인에 QA 역할 확인(P7), Audit 이벤트 3개 등록(`ASSIGNEE_CHANGED`, `DOCUMENT_PRESENTED`, `FRONT_ROOM_RESULT_RECORDED`) | 중 |
| 최윤지 | 검색 입력 `department_codes`가 1개가 됨(P1) — 받기만 하므로 영향 없음 예상. 검색 ACL을 정할 때 **부서 단위로 막지 않기**를 확인 (아래 §4) | 소 |
| 전원 | 용어집 "QA Review" → "책임자 검토"(P6), 역할 값 목록(P9) | 소 |

## 4. 남는 질문

| 질문 | 관련 담당 |
|---|---|
| 담당자를 **다른 부서** 사람으로 바꿔야 할 때 (부서도 바뀜): 담당자 본인이 할 수 있는지, Back Room Lead만 하는지 | 유수환 |
| 추가 자료 요청으로 만든 새 Action Item을 원래 요청과 연결할지 | 유수환 |
| 검색 ACL 범위: 부서 매핑은 "누가 모으는지"이고 문서 소유 부서와 다를 수 있습니다 (예: Validation 부서 담당자가 QA 소유 VR-0412를 찾아야 함). ACL을 **부서 단위로 걸면 정답 문서가 안 보일 수 있습니다.** 공개 등급 기준을 유지하는지 확인 | 신예림, 최윤지 |
| `FRONT_ROOM_RESULT_RECORDED` 결과를 어디에 저장할지 (Action Item 칸 vs 별도 테이블) | 신예림 (DB 자율), 유수환 |
| 책임자 부재 시 `backup_id`로 자동 넘길지 | 유수환 |

## 5. 합의 체크리스트

| # | 항목 | 합의할 사람 | 상태 |
|:---:|---|---|---|
| P1 | 부서 배열 유지 + 1개 제한 | 신예림, 최윤지 | PROPOSED |
| P2 | 부서가 다르면 DRAFT에서 분리 | 신예림 | PROPOSED |
| P3 | `assignee_id`, `reviewer_id` | 신예림 | PROPOSED |
| P4 | 인원 등록표 형식 | 신예림 | PROPOSED |
| P5 | 담당자 본인 변경 + `ASSIGNEE_CHANGED` | 신예림 | PROPOSED |
| P6 | 책임자 review = `QA_REVIEW`, 결정자 = `reviewer_id` | 신예림, 전원(용어) | PROPOSED |
| P7 | Front Room 열기 = Release Gate, 공개 승인 = QA, `DOCUMENT_PRESENTED` | 신예림 | PROPOSED |
| P8 | 결과 표시 + `FRONT_ROOM_RESULT_RECORDED` | 신예림 | PROPOSED |
| P9 | 역할 값 목록 | 전원 | PROPOSED |
