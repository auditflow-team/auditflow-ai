# 마스터 데이터 — 증빙 유형 · 문서 대응 · 부서 매핑 · 필수 증빙

| | |
|---|---|
| 담당 | 유수환 (도메인 내용) |
| 코드 | [`backend/app/master_data.py`](../backend/app/master_data.py) |
| 테스트 | [`tests/backend/master_data/test_master_data.py`](../tests/backend/master_data/test_master_data.py) |
| 상태 | **내용·형식 확정** (2026-11-05, 유수환·신예림 합의) — 코드 목록·변환 함수·부서 매핑은 이 모듈, 문서별 코드는 DB `documents.evidence_type_code`(시드가 `evidence_code_for()`로 채움, [db-schema](db-schema.md)). Required Evidence Matrix는 §4 (형식 합의 2026-11-05, v1 내용 확정) |

근거 데이터는 [`backend/dummy_data/`](../backend/dummy_data/README.md) xlsx 문서목록 109건의 문서유형·담당부서 분포입니다.

---

## 1. 증빙 유형 코드 (12개)

| 코드 | 표시 이름 | 코드 | 표시 이름 |
|---|---|---|---|
| `SOP` | SOP | `CAPA` | CAPA |
| `CHANGE_CONTROL` | 변경관리 | `MBR` | MBR |
| `VALIDATION` | Validation | `QI` | QI |
| `STABILITY` | Stability | `COA` | CoA |
| `DEVIATION` | Deviation | `TRAINING` | 교육 기록 |
| `CALIBRATION` | 교정 기록 | `OTHER` | 기타 |

- Validation은 Protocol·Report·원자료를 나누지 않고 `VALIDATION` 하나로 둡니다. 세분화 여부는 Required Evidence Matrix를 정할 때 결정합니다.
- xlsx 문서유형 "기타"는 감사관이 따로 요청하는 자료(CoA, 교육, 교정)만 코드를 나눴습니다. 함정 문서(EMAIL-2507 내부 참고 전용, RECON-2507 상호참조 목록)는 필수 증빙을 채운 것처럼 처리되지 않도록 `OTHER`에 둡니다.

## 2. 문서 → 증빙 코드 — `evidence_code_for(document_type, document_number)`

문서 1건에 코드 1개입니다.

1. xlsx 문서유형으로 결정: `SOP`→SOP, `변경관리`→CHANGE_CONTROL, `Validation`, `Stability`, `Deviation`, `CAPA`, `MBR`, `QI` → 같은 이름 코드
2. 문서유형이 `기타`일 때만 문서번호로 결정

   | 문서번호 | 코드 | 해당 문서 |
   |---|---|---|
   | `-COA-` 포함 | `COA` | DOC-094, 095 |
   | `TRN-`로 시작 | `TRAINING` | DOC-093 |
   | `EQ-`로 시작 | `CALIBRATION` | DOC-096 |
   | `SAMPLE-`로 시작 | `STABILITY` | DOC-097 (Stability 시료 인수인계) |

3. 어디에도 맞지 않으면 `OTHER` (DOC-098, 099, 100)

109건 결과: SOP 20 · VALIDATION 20 · DEVIATION 17 · STABILITY 16 · CHANGE_CONTROL 15 · CAPA 6 · MBR 5 · QI 3 · OTHER 3 · COA 2 · TRAINING 1 · CALIBRATION 1 (테스트로 고정).

`documents.document_type`에는 xlsx 원문이 그대로 남고, 변환 결과는 `documents.evidence_type_code`에 저장됩니다. 시드는 규칙을 다시 구현하지 않고 이 함수를 그대로 부릅니다. 다른 모듈은 문서의 코드가 필요하면 **DB 칸을 읽습니다.**

> 규칙을 바꾸면 DB 값은 시드를 다시 돌려야 바뀝니다. 규칙 변경 PR에는 재시드 필요 여부를 적어 주세요.

## 3. 부서 매핑 — `departments_for(evidence_codes)`

부서 코드: `QA`(QA) · `VALIDATION`(Validation) · `PRODUCTION`(생산)

| 증빙 코드 | 부서 |
|---|---|
| SOP · CHANGE_CONTROL · DEVIATION · CAPA · QI · OTHER | `QA` |
| VALIDATION · STABILITY · CALIBRATION | `VALIDATION` |
| MBR · COA · TRAINING | `PRODUCTION` |
| 매핑에 없는 코드 · 빈 목록 (fallback) | `QA` |

- 유형마다 xlsx 다수 부서를 대표 부서로 정했습니다. SOP(QA 14 / 생산 4 / Validation 2), Validation(Validation 14 / QA 6)은 소유 부서가 갈리지만 대표 부서 하나로 매핑합니다.
- 부서 매핑은 "누가 자료를 모을지"를 정합니다. 문서의 `owner_department`와는 다른 값이며, 두 값을 비교하지 않습니다.
- 반환값은 `[(부서 코드, 규칙 ID)]`입니다. 규칙 ID는 `department_assignments.rule_id`에 남길 값입니다: `DEPT-<증빙 코드>`, fallback은 `DEPT-FALLBACK-QA`.

## 4. Required Evidence Matrix — `required_codes_for(evidence_type_codes)`

Action Item이 요청한 증빙 코드 → **함께 제출돼야 할 증빙 코드**입니다. 형식은 신예림과 합의했습니다(2026-11-05). 적용(REQ-01)은 Rule Engine(신예림)이 합니다.

```
Action Item.evidence_type_codes ──required_codes_for()──▶ RequiredEvidence
                                                            ├ codes        필수 코드 (정렬, 요청 코드 자신 포함)
                                                            │                 │
제출 문서들의 documents.evidence_type_code ────────────────────┼─────────────────┴──▶ REQ-01: 빠진 코드 → DOC_MISSING (BLOCKING)
                                                            └ undetermined 판단 못 한 요청 코드 ──▶ REQ-02: POTENTIAL_GAP (WARNING)
```

반환 형식 — 2026-11-11 유수환·신예림 합의 (11/12 안건 5). 예전에는 `OTHER`가 하나라도 섞이면 전체가 `None`이 되어, `[CAPA, OTHER]` 요청에 CAPA가 없어도 경고만 나왔습니다.

| 입력 | 반환 | Rule Engine 처리 (신예림) |
|---|---|---|
| 빈 목록 (요청 코드 없음) | `None` | REQ-02 `POTENTIAL_GAP` |
| 표에 있는 코드만 | `RequiredEvidence(codes=(...), undetermined=())` | 제출 문서 코드에 없으면 REQ-01 `DOC_MISSING` |
| 표에 있는 코드 + `OTHER`(또는 목록 밖 코드) | `RequiredEvidence(codes=(아는 코드), undetermined=(OTHER, ...))` | 아는 코드는 REQ-01로 정상 검사(누락이면 BLOCKING), `undetermined`는 REQ-02 `POTENTIAL_GAP` |
| `OTHER`만 | `RequiredEvidence(codes=(), undetermined=("OTHER",))` | REQ-02 `POTENTIAL_GAP` (통과로 보지 않음) |
| 정말 필수가 없음 | `RequiredEvidence(codes=(), undetermined=())` | 통과 (v1 표에는 해당 코드 없음) |

- 목록 밖 코드는 입력 단계(Action Item API·LLM 추출)에서 이미 걸러지지만, 들어오더라도 `undetermined`로 보내 통과로 보지 않습니다 (fail-closed).

- 버전: `MATRIX_VERSION = "2026-11-05.v1"`. 검증 기록(`VALIDATION_RUN`)에 함께 남깁니다. 표를 바꾸면 버전을 올립니다.
- 제출 문서의 `evidence_type_code`가 NULL이거나 `OTHER`이면 필수를 채운 것으로 보지 않습니다 (REQ-01 쪽 규칙).

**v1 내용: 각 코드는 자기 자신만 필수**

| 요청 코드 | 필수 코드 |
|---|---|
| SOP · CHANGE_CONTROL · VALIDATION · STABILITY · DEVIATION · CAPA · MBR · QI · COA · TRAINING · CALIBRATION | 각각 자기 자신 |
| `OTHER` | 표에 없음 → `undetermined` (REQ-02 사람 확인) |

- **자기 자신만이어도 의미가 있습니다.** 요청한 종류의 문서가 실제로 들어 있는지 강제합니다. 예: Validation 결과 요청에 비슷한 SOP(DOC-003 예시값)만 제출하면 VALIDATION이 없어 `DOC_MISSING`. 상호참조 목록(DOC-100, OTHER)만 제출해도 `DOC_MISSING`.
- **다른 코드를 묶지 않은 이유:** Deviation이 모두 CAPA로 이어지지는 않고(더미 Deviation 17건 중 CAPA가 붙은 사건은 일부), 변경관리가 모두 Validation을 요구하지도 않습니다. 묶으면 정상 제출을 BLOCKING하는 오탐이 생깁니다. Protocol/Report 같은 세부 구분도 v1에서는 하지 않습니다(§1).
- **`OTHER`를 넣지 않은 이유:** OTHER 문서는 필수를 채울 수 없으므로, 넣으면 항상 누락이 됩니다.
- `[VALIDATION, OTHER]`처럼 섞이면 VALIDATION은 정상 검사하고 OTHER 부분만 사람 확인입니다 (2026-11-11 변경 전에는 전체가 `None`이 되어 VALIDATION 필수 검사도 건너뛰었음).
- 본문에 적힌 첨부·원자료 누락(DOC-025·041·078)은 Matrix가 아니라 Context Checker가 잡습니다 ([context-checker.md](context-checker.md)).

## 5. 아직 정하지 않은 것

| 항목 | 관련 담당 |
|---|---|
| `documents.owner_department` 값(`Validation`, `생산`)과 부서 코드(`VALIDATION`, `PRODUCTION`)의 표기 차이 — 지금은 비교하는 코드가 없어 영향 없음 | 신예림 |
