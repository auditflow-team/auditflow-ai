# X3 — 메타데이터 신호 RRF 결합 (오프라인 dev 평가)

담당: 최윤지 · 실험일 2026-11-08 · 기준 커밋 `feb33fa` · **결과: Recall@10 개선 없음. X3-a만 부작용 없이 Recall@5 +1문항**

> 오프라인 실험 기록입니다. Baseline·서비스 검색 코드, 실험 DB, Gold, 원본 문서는 바꾸지 않았고 이 모듈은 어디서도 import되지 않습니다.
> Gold **dev 30건만** 사용(holdout 미사용). ACL 미적용(`offline_no_acl`, 허용 집합 = Scope 마스크) — ACL 검증 결과가 아닙니다.

## 조건 (실행 전 고정)

| 조건 | 목록 (문서 RRF k=60, 동일 가중치) |
|---|---|
| Baseline | BM25 Top 50 + Dense Top 50 (청크 → 문서) |
| X3-a | + 식별자 목록: 질의 `IDENTIFIER` 매치를 정규화(대문자, 구분자 → `-`)해 `document_number`와 **전체 문자열 일치**한 문서 |
| X3-b | + 유형 목록: `EVIDENCE_TYPES` 표시 이름 + `CODE_HINTS`를 기계적으로 분해한 용어 사전으로 질의에서 `evidence_type_code`를 찾고, 그 코드의 Scope 내 문서를 전체 코퍼스 Dense 최고 청크 점수 순으로 나열 |
| X3-c | + 둘 다 |

- 규칙 파일 `storage/rag/x3/rules.json` SHA-256 `2c6b8635377d03e20ac7f919ee16346f905a36f0e0a6bb24ea4178c29dae7fbe` (용어 추가 없음, 2개 이상 코드에 걸친 용어 `원자료` 제외).
- 하드 필터 없음. 승인 상태·버전·유효일자·Gold·workbook 평가 컬럼은 순위 신호로 쓰지 않음. 기존 후보는 제거하지 않음.
- 사전 검증: 정규화 충돌 0, `DEV-2507-03` ≠ `DEV-2507-03-INV`, `CODE_HINTS` ⊆ `EVIDENCE_TYPES`, 문서유형 → 코드 매핑 불일치 0.
  유형 목록이 켜진 13문항 중 9문항에서 같은 코드의 hard negative가 함께 올라갈 수 있음(사전 확인).

## 결과

| 조건 | **R@10** | R@5 | MRR@5 | MRR@10 | nDCG@5 | nDCG@10 | HN@5 | HN@10 | 후보 내 정답 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Baseline | **0.7500** | 0.6278 | 0.5811 | 0.5956 | 0.5355 | 0.5851 | 12 | 17 | 59/68 |
| X3-a | 0.7500 | **0.6611** | 0.6144 | **0.6248** | **0.5715** | **0.6106** | 12 | 17 | 59/68 |
| X3-b | 0.7444 | 0.6278 | 0.5822 | 0.5864 | 0.5295 | 0.5763 | 11 | 17 | 59/68 |
| X3-c | 0.7444 | 0.6611 | **0.6156** | 0.6156 | 0.5629 | 0.5991 | 11 | 17 | 59/68 |

- X3-a: G008 DOC-071 8위 → 1위(문서번호 `DEV-2507-03` 정확 일치), G013 DOC-073 3위 → 2위. 하락 0건. bootstrap CI 하한 0.
- X3-b: Top 5 회복 2(G011 DOC-094 7→1, G027 DOC-073 6→5) / 누락 2(G012 SOP DOC-006 1→7, G026 DOC-021 4→12). Top 10에서 G026 DOC-021 신규 누락.
- 사전의 일반어 `결과`→STABILITY, `조사`→DEVIATION이 G017·G027·G029에서 무관한 유형을 켬. G029에서는 hard negative CoA(DOC-094)가 1위로.
- 후보 밖 정답 9건과 후보 내 11위 이하 16건(=Top 10 누락 25건)은 어느 조건에서도 줄지 않음.

## 실행

```bash
PYTHONPATH='ai;backend' python -m rag_x3 freeze
PYTHONPATH='ai;backend' python -m rag_x3 precheck --sha256 <hex> --env-file .env.rag-local --gold <xlsx>
PYTHONPATH='ai;backend' HF_HUB_OFFLINE=1 python -m rag_x3 run --sha256 <hex> --env-file .env.rag-local --gold <xlsx> --cache storage/hf_cache
```
원시 결과: `storage/rag/x3/{rules.json, precheck.json, x3-eval.json}` (Git 제외). 단위 테스트 없음 — 규칙 해시와 Baseline Top 5 재현을 실행 중 검사.
