# 용어집 (Glossary)

팀원 세 명이 같은 용어를 같은 의미로 쓰기 위한 정의입니다.
상태값과 데이터 구조는 [contracts.md](contracts.md), 담당자는 [ownership.md](ownership.md)를 참고합니다.

이 문서는 **용어의 의미**만 정의하며, 구현 방식은 정하지 않습니다.

---

## 1. 용어

| 용어 | 정의 | 참고 |
|---|---|---|
| **Audit Session** | 하나의 감사(시뮬레이션) 단위입니다. 감사 요청, Action Item, 증빙, 승인, 이벤트가 모두 하나의 세션에 속합니다. 시작 방식은 TBD입니다. | [contracts §1](contracts.md#1-공통-식별자와-형식) |
| **Audit Request** | Front Room에서 접수한 감사관의 요청 원문 하나입니다. | [contracts §3](contracts.md#3-주요-api) |
| **Action Item** | 감사 요청을 처리 가능한 단위로 나눈 항목입니다. LLM(기본 GPT-5.4-mini)이 초안을 추출하고, **사용자가 확인한 뒤에야** 다음 단계로 넘어갑니다. | [contracts §4.1](contracts.md#41-action-item-상태--proposed) |
| **Evidence (증빙)** | Action Item에 대한 응답 근거로 **사용자가 선택해 제출한 특정 문서 버전**입니다. 검색 결과는 증빙이 아니라 **증빙 후보**입니다. | |
| **DocRef** | 문서 하나의 특정 버전을 가리키는 `document_id` + `version` + `sha256` 묶음입니다. 증빙, 승인, Export는 모두 DocRef 단위로 다룹니다. 이름은 PROPOSED입니다. | [contracts §1](contracts.md#docref--문서-버전-식별자) |
| **Required Evidence Matrix** | Action Item 유형별로 반드시 제출해야 하는 증빙 유형을 정한 표입니다. 도메인 내용은 유수환, Rule Engine 적용은 신예림이 맡습니다. | |
| **Contextual Retrieval** | 색인할 때 LLM이 각 청크에 그 문서 안에서의 맥락 설명을 붙여 검색 품질을 높이는 기법입니다. LLM은 **색인용 문맥 생성**에만 관여하며, 검색 결과를 판단하지 않습니다. | |
| **Hybrid RAG 검색** | 키워드 검색(BM25)과 의미 검색(BGE-M3)을 결합하고 다시 정렬(Reranker)하는 검색입니다. ACL이 허용한 범위 안에서만 검색합니다. 세부 구현은 최윤지 자율입니다. | |
| **검색 관련성 (Relevance)** | 문서가 질의와 **얼마나 관련 있어 보이는지**를 나타내는 검색 점수입니다. 검색 평가(E0/E1/E2)의 대상입니다. | §2 |
| **증빙 적격성 (Eligibility)** | 문서가 해당 Action Item의 **증빙으로 제출 가능한지**에 대한 판정입니다. Rule Engine이 판단합니다. | §2 |
| **Rule Engine** | 증빙 적격성과 오류를 **Python 규칙**으로 검증하는 모듈입니다. LLM이 판정하지 않습니다. 내부 구현은 신예림 자율입니다. | [contracts §4.2](contracts.md#42-rule-engine-오류-코드--목록-confirmed--의미심각도-proposed) |
| **Context Checker** | 요구 내용과 제출된 증빙 사이의 **잠재적 공백**을 찾아 `POTENTIAL_GAP`으로 알리는 검사입니다. 최종 판단은 사람이 합니다. 구현 방식은 신예림 자율입니다. | |
| **Error Ticket** | Rule Engine이 찾은 문제를 담당 부서가 해결하도록 추적하는 티켓입니다. | [contracts §4.3](contracts.md#43-error-ticket-상태--목록-confirmed) |
| **ACL** | 역할과 부서에 따라 어떤 문서를 검색, 열람, 제출, 공개할 수 있는지 정한 접근 제어입니다. 검사는 서버에서 합니다. | [contracts §1](contracts.md#actorcontext--요청-주체) |
| **책임자 검토** (구 "QA Review") | 그 Action Item의 **책임자(`reviewer_id`)** 가 검증 결과와 증빙을 검토해 승인하거나 반려하는 절차입니다. 상태 값은 `QA_REVIEW`이고, 승인하면 `AUDIT_READY`가 됩니다. 책임자가 없으면 임의 배정하거나 검토 완료로 처리하지 않습니다. **QA 공개 승인과 다릅니다.** (P6, 2026-11-10 확정) | [ADR-011](architecture-decisions.md#adr-011-mvp-개발-범위--인증권한-관리-고도화-제외-핵심-업무-흐름-유지) |
| **AUDIT_READY** | Action Item의 대응이 검증과 책임자 검토를 통과해 **감사 대응 준비가 끝난** 상태입니다. **외부 공개 허가가 아닙니다.** | [contracts §4.4](contracts.md#44-audit_ready--approved_for_release--구분-confirmed--적용-단위-proposed) |
| **APPROVED_FOR_RELEASE** | 특정 문서 버전(DocRef)을 **외부에 공개해도 된다**는 QA의 공개 승인 상태입니다. 무효화될 수 있습니다. | [contracts §4.4](contracts.md#44-audit_ready--approved_for_release--구분-confirmed--적용-단위-proposed) |
| **Release Gate** | 문서가 외부로 나가기 직전에 공개 승인(DocRef 일치), 승인 무효화 여부, ACL을 확인하는 **공통 차단 지점**입니다. 모든 외부 공개 경로가 이곳을 거칩니다. | [contracts §7](contracts.md#7-release-gate--zip-export-연동-조건), [ADR-006](architecture-decisions.md#adr-006-release-gate를-외부-공개의-단일-차단-지점으로-사용) |
| **QA Head 감사 종료** | QA Head가 Audit Session을 종료하는 행위입니다. **문서 공개 승인과는 별개**입니다. | |
| **Audit Trail** | 주요 업무 이벤트를 누가, 언제, 무엇을 했는지 **append-only**로 남긴 기록입니다. | [contracts §6](contracts.md#6-audit-trail-연동-조건) |
| **ZIP Export** | Release Gate를 통과한 **공개 승인 증빙만** 묶어 내려받는 기능입니다. 다운로드할 때마다 Release Gate를 다시 실행합니다. | [contracts §7](contracts.md#7-release-gate--zip-export-연동-조건) |
| **Front Room / Back Room** | Front Room은 감사관을 상대하며 요청을 접수하는 화면입니다. Back Room은 부서별로 증빙을 찾고, 선택하고, 검증하는 내부 작업 화면입니다. | |
| **Gold Set** | 검색 평가용 정답 데이터입니다. 관련성 라벨은 최윤지, 적격성 라벨은 신예림이 만듭니다. 시험셋은 분리 후 동결합니다. | [ownership §8](ownership.md#8-공유-데이터) |
| **기준 범위** | 시연 감사가 다루는 제품 · Lot · 변경번호 묶음입니다. 합성 데이터 v1은 P-01 · L-2507 · CHG-2507입니다. | [합성 데이터](../backend/dummy_data/README.md) |
| **Hard negative (유사 문서)** | 질의와 관련 있어 보이지만 기준 범위·버전·승인상태가 달라 정답이 아닌 문서입니다. 검색 평가와 Rule Engine 차단 테스트에 씁니다. | [합성 데이터](../backend/dummy_data/README.md) |
| **E0 / E1 / E2** | 검색 구성별 평가 단계입니다. 각 구성은 최윤지가 정의합니다. 결과 수치는 **실제로 측정한 값만** 기록합니다. | |
| **SIMULATION** | 이 플랫폼은 합성 데이터 기반 시뮬레이션이며 실제 규제 업무에 쓸 수 없습니다. 화면과 결과물에 `SIMULATION / NOT FOR REGULATORY USE`를 표시합니다. | |

## 2. 반드시 구분할 개념

| 구분 | 앞의 것 | 뒤의 것 | 왜 구분하는가 |
|---|---|---|---|
| **검색 관련성 ≠ 증빙 적격성** | 질의와 관련 있어 보임 (검색 점수) | 증빙으로 제출 가능함 (Rule Engine 판정) | 관련성이 높아도 구버전이거나, 범위가 다르거나, 접근 제한 문서일 수 있습니다. |
| **증빙 적격성 ≠ 공개 승인** | 내부적으로 증빙으로 쓸 수 있음 | 외부에 공개해도 됨 (QA 공개 승인) | 적격한 증빙이어도 외부 공개는 QA가 별도로 승인해야 합니다. |
| **AUDIT_READY ≠ APPROVED_FOR_RELEASE** | Action Item 대응 준비 완료 | 문서 버전 외부 공개 승인 | 준비가 끝났다는 것이 공개 허가를 뜻하지 않습니다. |
| **QA 공개 승인 ≠ QA Head 감사 종료** | 문서 단위 공개 허가 | 세션 단위 감사 종료 | 감사를 종료해도 미승인 문서는 공개되지 않고, 공개 승인을 해도 감사는 종료되지 않습니다. |
| **문서 승인(`UNAPPROVED` 코드) ≠ 공개 승인** | 사내 문서관리 기준의 발효 여부 | QA의 외부 공개 승인 | Rule Engine의 `UNAPPROVED`는 문서관리 상태를 뜻합니다. (PROPOSED 정의) |
| **증빙 후보 ≠ 선택된 증빙** | 검색 패널에서 후보로 넘김 | 증빙 패널에서 선택하고 제출함 | 검증은 사용자가 선택한 증빙에만 적용됩니다. |
| **Mock ≠ 실제 구현** | 연동을 위한 임시 동작 | 실제로 동작하는 기능 | Mock은 PR에 명시하며, 완료된 기능으로 보고하지 않습니다. |
