# 최종 RAG 후보 인계 준비

SIMULATION / NOT FOR REGULATORY USE

**상태: 코드 인계 가능 / 최종 후보 3종 미생성 / S7·L2 최종 평가 시작 불가.**
코퍼스 DB 접속 실패, 2차 감사 요청 원문 계약 미확인, 병렬 GPU 격리 미확인 때문에
최종 시험셋에 대한 검색·모델 추론을 실행하지 않았습니다. 가짜 결과로 파일을 채우지 않았습니다.

## 고정 출처

- 운영 코드: `754289434986b7e7dfc4d5a32ee89f139d137f17`
- 데이터: `f7b82267e35c522c9e046f5f5f4ef921f1e438ed`
- 파일: `backend/dummy_data/gold_final_v1/AuditFlow_AI_GoldSet_final_G061_G110.xlsx`
- SHA-256: `c9328cf3ab1c0cbc3681dee0bd9c715c7f766fffb3765a9692afab1bc92d85d2`
- 데이터 변경 결정은 prereg addendum A6에 기록했습니다. 기존 A1 해시는 그대로 보존합니다.
- E16 재사용: `5938dc34bbae877abd068296a6ae76908d82d100`의 모듈 5개, 알고리즘 수정 없음.

## 구현

`ai/rag_gold_v2/final_candidates.py`의 `freeze`, `preflight`, `primary`, `extract`, `secondary` CLI를 사용합니다.
모든 JSON은 배타적으로 생성합니다. 같은 이름의 출력·시작 영수증이 있으면 중단합니다.
최종 실패 후 임의로 시작 영수증을 삭제하거나 재실행하지 마세요. 코드와 데이터 해시는 별도입니다.

1차 출력은 `per_query.final[qid].off/on.A.base`, `.B.cerrf`이며 기존 E16 문서 순위·지표 계약을 유지합니다.
Gold 라벨은 검색에 전달하지 않고 지표 계산에만 씁니다. Scope ON은 기존 `scope_from_gold`만 사용합니다.

2차 입력 생성은 DB를 쓰는 운영 API를 호출하지 않고 기존 순수 추출·보정·병합·request_text·게이트 함수를 호출합니다.
원문과 question_id 이외의 열은 추출 경계에서 거부합니다. 실패 문항과 모든 Action Item을 보존합니다.
모델 응답 snapshot/id/created, prompt_version, METHOD_VERSION, raw/input 해시를 기록합니다.
실제 외부 API 호출에는 운영 system prompt와 검증된 원문 문자열만 전달합니다. 자동 SDK 재시도는 끕니다.

2차 후보는 `per_query.secondary_action_items[action_item_id]`에 question_id·query=request_text·gold_query·scope를 기록하며,
성공한 항목만 `extracted.A.base/B.cerrf`를 가집니다. 차단 항목은 `extracted=null`과 사유를 보존합니다.
Scope OFF/ON을 추가하지 않습니다. `questions`에는 추출 실패/빈 항목도 남습니다.
문항별 순위 결합·실패 지표가 미확정이므로 `question_metrics=null`입니다.
이 Action Item 확장 형식은 기존 final_judge/S7/L2의 2차 모드와 연결 검증이 필요하며 완성된 판정기로 주장하지 않습니다.

## 원문 계약 확인

이번 엑셀은 같은 최종 50문항의 출처로 승인됐습니다. 다만 `query`가 A4의 감사 요청 원문이라는 근거는 아직 없습니다.
이를 자동 복제하지 않았습니다. 아래 JSON을 별도 검증된 원문으로 준비하고 근거를 기입해야 합니다.
`validation/raw-source-requirements.json`에 필요한 ID와 금지 필드를 기록했습니다.

```json
{
  "provenance": {
    "source_commit": "<고정 커밋>",
    "source_path": "<원문 출처>",
    "source_sha256": "<출처 바이트 해시>",
    "raw_text_contract_evidence": "<등록 문서 또는 담당자의 원문 동일성 확인 근거>"
  },
  "records": [ {"question_id": "G061", "raw_text": "<검증된 원문>"} ]
}
```

records는 G061~G110 정확히 50개여야 합니다. Gold Scope·정답·hard negative·answer·evidence는 넣지 마세요.
원문이 본 파일 query와 같다는 근거가 확인되면 같은 50 query를 이 경계로 분리할 수 있습니다.

## 검증과 실행 명령

Worktree 루트에서 실행합니다. 연결 문자열·키는 안전한 프로세스 환경에만 설정하고 커밋하지 마세요.
`.env` 전체를 로드하지 않습니다. 특히 기존 루트의 tracing=true를 상속하지 않습니다.

```powershell
$env:PYTHONPATH='ai;backend'
$env:LANGCHAIN_TRACING_V2='false'
$env:LANGCHAIN_TRACING='false'
$env:LANGSMITH_TRACING='false'
$env:OTEL_SDK_DISABLED='true'
$env:HF_HUB_OFFLINE='1'
$env:PYTHONDONTWRITEBYTECODE='1'
# RAG_STRUCTURE_DATABASE_URL은 검증된 auditflow_rag_structure DB로만 설정
# OPENAI_API_KEY는 2차 extract에만 필요

python -m rag_gold_v2.final_candidates preflight --out storage/final-corpus-preflight.json
```

현재 `validation/readiness-template.json`은 실행을 허용하지 않는 상태입니다.
조건을 실제 확인한 뒤 별도 readiness 파일에 증거를 연결하고 runtime_commit(실행 HEAD),
config_sha256(고정 config의 바이트 해시), 각 확인 상태를 기록합니다.
`raw_source_contract_verified`와 `raw_source_sha256`도 extract 전에 확인해야 합니다.
이 파일의 false를 근거 없이 true로 바꾸지 마세요.

`validation/frozen-config.json`은 현재 구현과 A6의 실행 전 설정입니다. 전용 manifest/sha256에서 해시를 확인합니다.
구현을 바꾸면 결과 확인 전에 개발 검증·변경 기록·새 config·readiness를 다시 준비해야 합니다.
A5처럼 추후 추가되는 문서는 코드 해시를 바꾸지 않지만 실행 HEAD와 readiness는 다시 결합해야 합니다.

```powershell
python -m rag_gold_v2.final_candidates primary --config reports/rag/final-candidates/validation/frozen-config.json --config-sha256 <해시> --readiness <검증된-readiness.json> --gold backend/dummy_data/gold_final_v1/AuditFlow_AI_GoldSet_final_G061_G110.xlsx --cache <고정-HF-hub> --out reports/rag/final-candidates/primary/primary-candidates.json

python -m rag_gold_v2.final_candidates extract --config reports/rag/final-candidates/validation/frozen-config.json --config-sha256 <해시> --readiness <검증된-readiness.json> --raw-source <검증된-원문.json> --out reports/rag/final-candidates/secondary/action-item-inputs.json

# 위 파일의 SHA-256과 snapshot/버전·실행 기록을 A5에 기록하고 커밋한 후:
python -m rag_gold_v2.final_candidates secondary --config reports/rag/final-candidates/validation/frozen-config.json --config-sha256 <해시> --readiness <A5-커밋에-결합된-readiness.json> --gold backend/dummy_data/gold_final_v1/AuditFlow_AI_GoldSet_final_G061_G110.xlsx --cache <고정-HF-hub> --inputs reports/rag/final-candidates/secondary/action-item-inputs.json --inputs-sha256 <고정-입력-해시> --a5 reports/rag/prereg/final-v1-prereg-addendum.md --out reports/rag/final-candidates/secondary/secondary-candidates.json
```

해시는 산출물 확정 후 계산하고, 이후 해당 파일을 수정하지 않습니다. 준비 패키지의 sha256.txt는 현재 파일만 다루며
미생성 최종 산출물의 해시를 가정하지 않습니다. 향후 실제 실행 패키지는 별도 최종 manifest/해시 목록으로 인계해야 합니다.

## 실행 전 남은 조건

1. RAG DB 복구/접근 확인 및 109문서·1393청크·E16 지문 일치. 기존 DB를 수정하거나 Docker를 재시작하지 않음.
2. 다른 Action Item 세션과 GPU 사용 시간·출력 격리 확인. 모델 revision은 로컬에 존재하나 실행 가능 증명은 아님.
3. A4 원문 동일성 근거와 원문 파일 고정. 질문셋 대상 지정만으로 원문 계약을 대체하지 않음.
4. 복수 Action Item 집계·실패 지표·2차 판정기 호환 계약 확정 또는 개별 후보 관찰만 하기로 명시적 합의.
5. A5 입력 해시 인계 및 필요한 1차 판정기 회귀 기록.

95개 개발 테스트 PASS. 최종 Gold를 테스트·튜닝에 사용하지 않았습니다.
초기 샌드박스 임시 폴더 권한 오류와 테스트 mock 격리 오류는 validation-report에 기록했습니다.
