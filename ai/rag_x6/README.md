# X6 STEP 1 — LLM Document Understanding PoC (DOC-001, DOC-024)

담당: 최윤지 · 2026-11-08 · 기준 커밋 `feb33fa` · **상태: 준비 완료, API 호출 미실행 (키는 루트 `.env`에 있음, 실행 승인 대기)**

> 검색 성능 실험이 아닙니다. Recall@10을 평가하지 않으며, 이 결과로 검색 정확도 개선을 주장하지 않습니다.
> 서비스 코드·DB·PDF·인덱스·임베딩·CODE_HINTS·Rule Engine은 바꾸지 않았고 이 모듈은 어디서도 import되지 않습니다.
> Gold·Holdout은 읽지 않습니다.

## ADR-004 판단
ADR-004(검토 중)의 LLM 허용 범위는 Action Item 추출과 **색인용 Contextual 문맥 생성**입니다. 이 PoC는 문서 단위 색인 문맥의
사전 단계로 보고 진행하며, 승인 여부·버전 적격성·유효성·제출 가능 여부·규정 적합성을 판정하지 않습니다(스키마에 해당 필드 없음).
LLM 재정렬이나 사용자에게 보여 주는 증빙 판단 등 다른 용도로 쓰려면 ADR-004에 새 결정을 먼저 추가해야 합니다.

## 고정값 (`storage/rag/x6/freeze.json`, SHA-256 `136f5ba1f69c629de359e998735b27fc0e3b66cd4b88fce9926acdd6d4460889`)
- 모델 `gpt-4o-mini`, temperature 0, max_completion_tokens 4000, 문서당 1회 + 재시도 최대 1회
- 프롬프트 `x6-profile-prompt-v1` (SHA-256 `58d03f20…b935`), 스키마 `x6-document-profile-v1` (SHA-256 `e7de9274…1508`)
- 입력: 저장소 PDF → `pdf_parser.PdfPageService` 페이지 원문 → `chunker.document.SourceDocument.index_text`(고정 문구 줄만 제거)
- DOC-001 `SOP-QA-021` v3.1, 4쪽, sha `93afbdaa…f675` · DOC-024 `CHG-2507-TR` v1.0, 5쪽, sha `9aeb2a08…f4cd`

## 파일
| 파일 | 역할 |
|---|---|
| `schema.py` | Pydantic: `Evidence`(page_number, exact_quote, DIRECT/REFERENCE/LIMITATION), `Claim`(SUPPORTED/UNKNOWN), `LlmProfile`, `DocumentIdentity`(DB 정본) |
| `prompt.py` | 고정 시스템 프롬프트(원문 우선·근거 필수·직접/참조 구분·근거 없는 부정 금지·생성 금지·판정 금지·모호하면 UNKNOWN) |
| `verify.py` | 결정론적 근거 검증: 페이지 범위, 공백 정규화 후 정확 인용 존재, 섹션별 근거 유형, UNKNOWN 오용 → VERIFIED_QUOTE / CHECK / UNKNOWN / INVALID |
| `__main__.py` | `prepare`(API 없음, 입력 고정·비용 추정) · `selftest`(합성 입력으로 검증기 확인) · `run`(키 필요) |

검증기는 **인용문이 원문에 있는지만** 확인합니다. 인용이 서술을 GMP 의미상 뒷받침하는지, DIRECT/REFERENCE 분류가 의미상 맞는지는 전문가 검토가 필요합니다.

## 환경변수
- `--env-file .env.rag-local`: 실험 DB URL (`RAG_STRUCTURE_DATABASE_URL`). 기존 `rag_step1` `load_environment()`로 읽습니다.
- `OPENAI_API_KEY`: `run`이 **프로젝트 루트 `.env`(Git 제외)를 자동으로 읽습니다**. 같은 `load_environment()`를 쓰되
  **이미 설정된 값은 덮어쓰지 않습니다** (우선순위: 셸 환경변수·`.env.rag-local` > 루트 `.env`). 적용하지 않은 변수는 이름만 출력합니다.
  `prepare`·`selftest`는 키를 읽지 않습니다. 새 env 파일을 만들거나 키를 명령줄에 적지 않습니다.
- API 오류 메시지는 출력·저장 전에 키 값과 `sk-…`·`Bearer …` 형태 문자열을 `***`로 가린 뒤 200자로 자릅니다. 원문 전체는 로그에 남기지 않습니다.

## PoC 결과 (2026-11-08, `storage/rag/x6/poc-results.json`)
- 호출 2회(재시도 0, 오류 0), `gpt-4o-mini-2024-07-18`, temperature 0, finish `stop`, 거부 없음, 스키마 유효 2/2.
- 토큰: DOC-001 입력 5,167 / 출력 850, 12.9 s · DOC-024 입력 5,457 / 출력 902, 12.6 s. 비용 약 $0.0026 (목록 가격 기준, 재확인 필요).
- 공식 검증(`verify.py`, 고정): 근거 페이지 유효 19/19, 정확 인용 일치 DOC-001 8/10 · DOC-024 7/9, INVALID 4.
  INVALID 4건은 PDF 줄바꿈으로 단어 중간에 생긴 공백("결론 은", "정정 으로", "간주하 지", "제 한")을 모델이 붙여 쓴 경우였고,
  공백을 모두 제거한 보조 비교에서는 19/19가 인용 페이지에 존재(날조 인용 0). 공식 판정은 바꾸지 않았습니다.
- 수동 검토 요약: REFERENCE 사용 0건, UNKNOWN 0건. DOC-024의 명시적 한계 일부(참석자 서명·LMS 원본은 별도 시스템) 누락,
  한계 문장 1건을 DIRECT 사실로, 교육 내용 1건을 한계로 잘못 분류. Validation 완료를 증빙한다고 주장한 항목은 없음.

## 실행
```bash
PYTHONPATH='ai;backend' python -m rag_x6 prepare  --env-file .env.rag-local
PYTHONPATH='ai;backend' python -m rag_x6 selftest   # 검증기 + env 덮어쓰기 방지 + 마스킹 (합성 값만 사용)
PYTHONPATH='ai;backend' python -m rag_x6 run --env-file .env.rag-local --freeze-sha256 136f5ba1…0889   # 실제 API 호출 (별도 승인)
```
결과: `storage/rag/x6/{freeze.json, poc-results.json}` (Git 제외).
