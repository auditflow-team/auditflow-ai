# X5 — 메타데이터 Contextual Indexing (오프라인 dev 평가)

담당: 최윤지 · 실험일 2026-11-08 · 기준 커밋 `feb33fa` · **결과: X5-a·X5-b 모두 채택하지 않음 (X4-a N=100보다 Recall@10 하락)**

> 오프라인 실험 기록입니다. Baseline·서비스 검색 코드, 실험 DB, 기존 인덱스·임베딩, Gold, 원본 PDF는 바꾸지 않았고 이 모듈은 어디서도 import되지 않습니다.
> Gold **dev 30건만** 사용(holdout 미사용). ACL 미적용(`offline_no_acl`, 허용 집합 = Scope 마스크). LLM 문맥 생성 없음.

## 데이터 버전 (모든 조건 동일, 실행 중 검사)
git `feb33fa` · PDF 109건 집합 SHA-256 `81eba435…c70c8` (DB `documents.sha256`과 일치) · xlsx `4561f263…7f1e42` ·
저장 태그 `…:975037032d992290` · 1,393청크 · 저장 벡터 SHA-256 `b1a18cc0…6a26`.
**Known limitation**: DOC-092 #7, DOC-095 #7에 잔여 평가 힌트 문구("참조: 유사 문서·다른 Lot …")가 있음(데이터 미수정).

## 조건 (`storage/rag/x5v2/config.json` SHA-256 `d31c00cebcbc73763407b89b396a20b7f7568360587046d79c42c1bfd8822e32`, 실행 전 고정)

| 조건 | 검색 텍스트 (BM25·Dense 공통) | N (청크) |
|---|---|---:|
| Baseline | 저장된 `index_text`·임베딩 | 50 |
| X4-a | 저장된 `index_text`·임베딩 | 100 |
| X5-a | `[Document Context]` Document Number / Title / Document Type + `[Original Chunk]` `index_text` | 100 |
| X5-b | X5-a + `Section: {section_path}` (NULL이면 생략) | 100 |

- 메타데이터는 DB 정본 값 중 xlsx 문서목록과 일치한 값만 사용 → 불일치 0건(109 × 3 필드 전부 사용).
- 이전 설정 `storage/rag/x5/config.json`(x5a-meta-context-v1, evidence code 포함·X5-b 한영 보류)은 정의가 달라 재사용하지 않고 보존.
- 임베딩: BgeM3 고정 revision, CPU, batch 8, max_tokens 8192, L2 정규화. 대조군: 원본 `index_text` 100청크 재임베딩 vs 저장 벡터 cos 0.99999988–1.0000002.
- 비용: X5-a 835 s · X5-b 1,061 s (1,393청크, CPU, 최대 RSS 2.6 GB). 평균 모델 토큰 157.5 → 190.7 / 199.8, BM25 토큰 119.5 → 137.2 / 144.4.

## 결과 (Dev 30)

| 조건 | **R@10** | R@5 | MRR@10 | nDCG@10 | 후보 macro / micro | HN@10 | 검색 p50/p95 (ms) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Baseline | 0.7500 | 0.6278 | 0.5956 | 0.5851 | 0.917 / 0.868 (59/68) | 17 | 5.04 / 8.27 |
| **X4-a** | **0.7667** | **0.6278** | **0.5956** | **0.5934** | **0.975 / 0.971 (66/68)** | 17 | 5.30 / 7.24 |
| X5-a | 0.7048 | 0.5333 | 0.5421 | 0.5426 | 0.970 / 0.941 (64/68) | 16 | 5.54 / 7.71 |
| X5-b | 0.7270 | 0.5444 | 0.5417 | 0.5487 | 0.975 / 0.956 (65/68) | 17 | 5.50 / 8.24 |

- X5-a vs X4-a Recall@10 −0.062, bootstrap CI [−0.144, −0.001]. X5-b vs X4-a −0.040, CI [−0.089, −0.001].
- Top 10 회복(vs X4-a): G020 DOC-058 하나. 신규 누락: X5-a 4(G007 DOC-056, G010 DOC-091, G011 DOC-023, G026 DOC-021), X5-b 4(G010, G011, G024 DOC-021, G026).
- 원인: 같은 문서의 모든 청크에 같은 머리글이 붙어 청크끼리 비슷해짐 → N=100 청크 목록의 서로 다른 문서 수가 Dense 48.4 → 34.3, BM25 57.0 → 49.7로 감소.
- DOC-092·095: G020에서만 24–69위로 등장, Top 10 진입 0, Hard Negative 아님 → 지표 영향 관측 없음.

원시 결과: `storage/rag/x5v2/{config.json, manifest.json, x5a/x5b-texts.json, x5a/x5b-vectors.npy, x5-eval.json}` (Git 제외).
단위 테스트 없음 — 설정·데이터 버전·인덱스 파일 해시와 Baseline Top 5 재현을 실행 중 검사.
