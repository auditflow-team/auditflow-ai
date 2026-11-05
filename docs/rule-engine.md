# Rule Engine (초안)

담당: 신예림 · 상태: **초안** · 코드: `backend/app/governance/rule_engine.py` · 규칙 세트 버전: `2026.11.05-matrix-v1`

입력·출력 계약은 [contracts.md §5-B](contracts.md#b-검색-결과--rule-engine)를 따릅니다. 규칙 표현과 실행 순서는 담당자 자율입니다.

## 1. 원칙

- 판정은 Python 규칙만 합니다. LLM 출력과 검색 점수는 입력으로 받지 않습니다.
- 호출자는 DocRef(document_id·version·sha256)만 보냅니다. 판정은 **DB에 저장된 문서 정보**로 합니다.
- 판단할 정보가 없으면 통과시키지 않습니다 (fail-closed).
- 같은 입력과 같은 규칙 세트 버전이면 같은 결과를 냅니다. finding 순서도 고정합니다.
- 결과의 `passed`는 BLOCKING finding이 없다는 뜻입니다. WARNING(`POTENTIAL_GAP`)은 차단하지 않지만, 결과에 남아 사람이 확인합니다.

## 2. 규칙

| 규칙 | 오류 코드 | 판정 |
|---|---|---|
| VER-00 | WRONG_VERSION | 등록되지 않은 문서 |
| VER-01 | WRONG_VERSION | 기준일(보통 감사일)에 효력이 없음: 시작 전, 종료 후, 시작일 없음 |
| VER-02 | WRONG_VERSION | 제출 버전 ≠ 등록 버전 |
| VER-03 | WRONG_VERSION | 제출 파일 해시 ≠ 등록 해시, 또는 등록 해시 없음 |
| VER-04 | WRONG_VERSION | 같은 문서번호의 더 최신 유효 버전이 있음 |
| APR-01 | UNAPPROVED | 문서 승인 상태가 `APPROVED`가 아님 (사내 문서관리 기준. 외부 공개 승인과 다름) |
| SCP-01·02·03 | SCOPE_MISMATCH | 문서가 특정 제품·Lot·변경번호에 한정돼 있는데, Action Item 범위와 다름. 문서 값이 NULL(공통·해당 없음)이면 검사하지 않음 |
| RST-01 | RESTRICTED | 공개 등급이 `AUDIT_DISCLOSABLE`이 아님 |
| REQ-00 | DOC_MISSING | 제출한 증빙이 없음 |
| REQ-01 | DOC_MISSING | Required Evidence Matrix가 요구하는 증빙 코드가 제출 문서들의 `evidence_type_code`에 없음. 코드가 NULL이거나 `OTHER`인 문서는 필수를 채운 것으로 보지 않음 |
| REQ-02 | POTENTIAL_GAP (WARNING) | 필수 기준을 판단할 수 없음(Action Item 요청 코드가 없거나 Matrix에 없는 코드, `required_codes_for`가 `None`) → 사람 확인. Matrix가 `()`(필수 없음)를 주면 통과 |

- **심각도:** `POTENTIAL_GAP`만 WARNING이고 나머지는 BLOCKING입니다 (contracts §4.2 PROPOSED).
- **필수 증빙 기준:** `ValidationScope.required_evidence_codes`(증빙 코드)로 받습니다. 증빙 제출이 Action Item의 `evidence_type_codes`를 `master_data.required_codes_for`(유수환)에 넣어 만듭니다. 원문 문서유형(`document_type`)이 아니라 저장된 `documents.evidence_type_code`와 비교합니다 (contracts §5-B·§9, 2026-11-05 확정). Matrix 버전(`MATRIX_VERSION`)은 `VALIDATION_RUN`에 남습니다.
- 2026-11-05에 필드 이름을 `required_document_types`에서 `required_evidence_codes`로 바꾸고, 규칙 세트 버전을 `2026.11.05-matrix-v1`로 올렸습니다(의미가 문서유형 이름 → 증빙 코드로 바뀜).
- **이번 버전에 없는 것:** 문서 본문을 봐야 하는 누락 판정(첨부·원자료 일부 누락 → `DOC_MISSING`, 더미 README §5 제안 수용)은 Context Checker가 맡습니다 ([context-checker.md](context-checker.md)).

## 3. 더미 데이터 평가

`backend/scripts/evaluate_rules.py`는 메타데이터 엑셀의 정답 라벨과 메타데이터 규칙(VER-01·04, APR-01, SCP, RST-01)의 결과를 비교합니다. 정답 라벨은 이 스크립트만 읽고, Rule Engine에는 전달하지 않습니다.

**측정 조건**
- 데이터: `backend/dummy_data/AuditFlow_AI_문서더미_109건.xlsx` (109건). main의 현재 파일과 PR #8의 1차 검수본 두 가지로 돌렸고, 결과가 같았습니다.
- 범위: 제품 P-01 · Lot L-2507 · 변경 CHG-2507, 기준일 2026-11-05
- 방식: 문서 1건을 증빙 1건으로 제출했다고 보고 판정. 파일 해시 규칙(VER-03)은 제외 (파일 바이트 검사라 정답 라벨과 무관)
- 엑셀에 `기대 오류 코드` 열이 있으면 평가 매핑과 같은지 대조합니다 (다르면 오류로 멈춤)
- 날짜·환경: 2026-11-05, 로컬 실행

**결과**

| 지표 | 값 |
|---|---|
| [전체] 혼동행렬 | TP 20 · FP 0 · FN 3 · TN 86 |
| [전체] 정밀도 / 재현율 | 1.000 / 0.870 |
| [메타데이터 판정 범위] 재현율 | 1.000 (FAIL 20건 모두 탐지, 오류 코드도 20건 일치) |
| 놓친 3건 (`DOC_MISSING`) | DOC-025·DOC-078(필수 첨부 누락), DOC-041(원자료 일부 누락). 본문 확인 필요 → Context Checker 범위. **전체 지표에서 빼지 않고 FN으로 셉니다.** |

이전 측정(100건 데이터, 2026-11-05): TP 20 · FP 0 · FN 3 · TN 77, 정밀도 1.000 / 재현율 0.870.

**해석할 때 주의할 점**
- 규칙은 contracts의 오류 코드 정의를 기준으로 썼습니다. 다만 이 데이터를 **본 뒤에** 작성했기 때문에, 이 수치는 처음 보는 데이터에서의 성능이 아닙니다. 남은 더미 문서나 새 시나리오로 다시 측정해야 합니다.
- 이 데이터에서는 Lot이 다른 문서가 모두 변경번호도 달라서, **Lot 규칙(SCP-02)을 꺼도 평가 수치가 그대로**였습니다. 단위 테스트가 이 경우를 잡습니다. 더미 데이터에 "Lot만 다른 문서"를 추가하면 평가로도 확인할 수 있습니다.
