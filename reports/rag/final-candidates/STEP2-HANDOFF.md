# STEP 2 — 예림님 1차 최종 후보 인계

SIMULATION / NOT FOR REGULATORY USE

**1차 후보는 생성·검증 완료되어 S7·L2 평가에 사용할 수 있습니다. 2차는 원문 계약 확인 대기입니다.**
기존 README/manifest/sha256.txt는 STEP 1 준비 당시의 불변 스냅샷입니다. 현재 실행 상태는 본 문서와
`manifest-step2.json`, `sha256-step2.txt`를 기준으로 확인하세요. 기존 결과/준비 파일은 덮어쓰지 않았습니다.

## 전달 파일

`primary/primary-candidates.json` — 395,432 bytes

SHA-256: `05d50c882b69ab32e59197c064897bedb269ec04f48cdc8e7c8b867b90fb7f58`

- `per_query.final`: G061~G110 정확히 50개, Gold query 유지.
- `off` / `on`: Gold Scope OFF/ON.
- `A.base`: B0. `B.cerrf`: B2. E16과 같은 순위·지표·CE 상세 구조.
- ranking의 첫 10개가 후보 Top10이며 11위 이후도 기존 순위를 보존합니다.
- 50문항 × 2 Scope × 2 후보 = 200셀.
- query·ID·Scope, 순위 유일성·Top10 집합·11위 이후 유지·CE-RRF·Recall/MRR/nDCG/HN 재계산 검증 PASS.

예림님 평가 코드에서 `--input <이 후보 파일> --set final50=final` 매핑으로 입력합니다.
1차만 기존 채택 판정에 사용하고, 2차 수치와 합치지 않습니다. S7 1회/L2 3회 조건은 기존 사전 등록 그대로입니다.

## 실행 출처와 DB

- code_commit: `754289434986b7e7dfc4d5a32ee89f139d137f17`
- data_commit: `f7b82267e35c522c9e046f5f5f4ef921f1e438ed`
- runtime_commit: `d3b0bac05d5f4cebec0cf4d59dc2ce79423b0baf`
- 데이터 SHA-256: `c9328cf3ab1c0cbc3681dee0bd9c715c7f766fffb3765a9692afab1bc92d85d2`
- A6의 사용자 승인 데이터 변경, A7의 Scope 입력 경계 수정은 최종 추론 전에 커밋했습니다.
- 기존 컨테이너 auditflow-rag-step1이 종료돼 있었던 것이 접속 실패 원인입니다.
  재생성/재적재 없이 기존 컨테이너만 기동하여 127.0.0.1:55434/auditflow_rag_structure로 접속했습니다.
  Action Item E2E의 auditflow-aiv 프로젝트·55481 포트·별도 볼륨은 변경하지 않았습니다.
- PostgreSQL 16.15, pgvector 0.8.7, 읽기 전용 SELECT. DB 데이터 쓰기·재색인·재임베딩 없음.
- 기존 RAG 컨테이너는 실행 후에도 유지했습니다. 다른 프로세스·컨테이너·GPU 작업을 종료하지 않았습니다.

## 코퍼스 검증

109문서·1393청크, structure-v1-800.

```text
model_tag: BAAI/bge-m3@5617a9f61b028005a4858fdac845db406aefb181:a294c9f1611c0820
input_fingerprint: b45693100469da8eb3c92b3ebb4d04d20ec01a7ed0b919cbf5fc43a1acad5e8e
doc_versions_sha256: 84a7c57ce3869a1d47f15892c3cf36e0f1df80d3dd1596f38df39c45736441f2
vectors_sha256: 5b8202fe03ce3c317d1c5bc42a51a0448f10d8aa5addf8f212e68612bfa9bc04
scope_metadata_sha256: 9eac86c47a8cf6e5c91fac11f11c102affbc2fa2b53c38d7f7388c7ef6c589fc
```

문서 수·청크 수·input/document-version 지문·모델 태그가 E16과 일치합니다.
vectors/scope-metadata 해시는 이번 관측값이며 기존 E16 전체 벡터·메타데이터 봉인과의 동등성을 별도로 주장하지 않습니다.
실제 query encoder 호환성 probe의 최소 cosine은 0.9999997615814209로 기준 0.9999를 통과했습니다.

## 실행 횟수·실패 기록

기존 95개 준비 테스트는 반복하지 않았습니다. 최초 CLI는 Gold Scope dict를 기존 함수의 pair 계약으로
넘기지 못해 모델 로드·검색·실행 시작 영수증 생성 전에 중단됐습니다. A7에 기록하고 입력 경계만 수정했습니다.
해당 경계의 신규 개발 Fixture와 기존 순위 계약 테스트 2개 PASS 후 첫 실제 최종 추론을 1회 완료했습니다.
최종 결과를 확인한 뒤 설정 변경·튜닝·재실행하지 않았습니다. 출력 파일은 해시 계산 후 변경하지 않았습니다.

## 2차 미실행의 정확한 계약 쟁점

대조 자료: prereg addendum A4의 `시험셋`, `입력`, `입력 생성` 행, PR #163 본문,
backend/dummy_data README의 Gold Set 정의, contracts §0-3 외부 전송 조건.

- A4: 같은 50문항 시험셋에서 운영 추출 경로로 request_text·추출 Scope를 고정하도록 지정.
- PR #163/필드 정의: query는 평가용 질의이며, 감사 요청 원문을 그대로 보존한 열이라는 정의는 없음.
- contracts §0-3: 외부 GPT에 보낼 수 있는 입력은 **감사 요청문**.
- 미확인 연결: **엑셀 query를 A4의 추출 원문 raw_text로 동일하게 간주해도 되는가**.

별도 원문 파일을 무조건 요구하는 것이 아닙니다. 기존 query가 해당 원문이라는 등록 근거나 담당자 확인이
있으면 question_id·raw_text만 분리하여 고정할 수 있습니다. 현재 근거가 없어 외부 GPT를 호출하지 않았습니다.
Gold 정답·Scope·hard negative·answer·evidence를 추출기에 전달하지 않았습니다.

따라서 `secondary/action-item-inputs.json`과 `secondary/secondary-candidates.json`은 아직 없고 해시도 없습니다.
원문 동일성 확인 → 1회 추출·입력 해시 인계 → A5 기록 → 평가 계약 확인 후 2차 후보 순서로 진행해야 합니다.
복수 Action Item 문항 집계와 실패 지표는 임의로 구현하지 않았습니다.

## 보안

외부 tracing 비활성화, OTEL disabled, HuggingFace offline, 로컬 고정 revision만 사용했습니다.
이번 1차 실행은 GPT/Jev 외부 API를 호출하지 않았으며 Holdout22에 접근하지 않았습니다.
접속 비밀번호/키/환경 파일을 커밋하지 않았습니다.
