# X2 — Cross-Encoder Reranker (오프라인 dev 평가)

담당: 최윤지 · 실험일 2026-11-08 · 기준 커밋 `feb33fa` · **결과: A·B 모두 채택하지 않음 (문서 RRF Baseline 유지)**

> 오프라인 실험 기록입니다. Baseline 코드·실험 DB·임베딩·검색 API는 바꾸지 않았고 이 모듈은 어디서도 import되지 않습니다.
> Gold **dev 30건만** 사용(holdout 미사용). ACL 미적용(`offline_no_acl: true`) — ACL 검증 결과가 아닙니다.

## 조건 (실행 전 고정)

| 항목 | 값 |
|---|---|
| 후보 | Structure, BM25 Top 50 + Dense Top 50 청크, Scope ON, 문서 RRF k=60. 질의당 평균 44.8문서, 전부 재정렬 |
| 후보 파일 | `storage/rag/rerank/candidates.json` SHA-256 `fb5671fd436d593a271bb7eca0380b9ac7815bc0cb2f899f7f452a6b7133963f` (Gold 라벨 없음, Baseline Top 5 30/30 재현 확인) |
| 모델 | `BAAI/bge-reranker-v2-m3` revision `953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e`, 입력 (질의, `index_text`), max_length 512, Sigmoid |
| A | 문서 RRF가 이미 쓰는 대표 청크 1개 |
| B | 검색된 청크 목록에서 문서당 최대 3개 (두 목록 중 최고 순위, 청크 위치 순), 문서 점수 = max |
| 중복 (옵션 b, 승인) | 같은 질의에서 byte-identical `index_text`는 1회만 추론하고 점수 재사용. 후보 제거 없음. 정확한 동점만 RRF 순서 |
| 실행 | RTX 2050 4GB, torch 2.11.0+cu128, float32, batch 16, TF32 off, 별도 venv. 평가는 CPU `.venv`에서 |

## 결과

| 조건 | Recall@5 | MRR@5 | nDCG@5 |
|---|---:|---:|---:|
| **Baseline (문서 RRF)** | **0.6278** | **0.5811** | **0.5355** |
| A (대표 청크 1개) | 0.4750 (−0.153) | 0.4633 (−0.118) | 0.3876 (−0.148) |
| B (청크 3개, max) | 0.5611 (−0.067) | 0.4544 (−0.127) | 0.4289 (−0.107) |

- paired bootstrap 95% CI: A Recall [−0.278, −0.047], A nDCG [−0.252, −0.057], B nDCG [−0.210, −0.012], B MRR [−0.253, −0.014] — 0을 포함하지 않음. B Recall [−0.200, +0.044].
- 정답 문서: A 회복 3 / 새로 누락 12, B 회복 7 / 새로 누락 8.
- 후보 내 누락 정답 25건 중 회복: A 3, B 7. 후보 밖 9건은 재정렬로 회복 불가 (DOC-036 4, DOC-037 2, DOC-056·057·091 각 1).
- B vs A: Recall +0.086 (9승 1패), nDCG +0.041. 대표 청크가 제목/헤더 청크일 때 본문 청크가 점수를 받음.
- 옵션 b와 기존 방식의 Top 5 차이: A·B 모두 0문항. Top 5 경계(5·6위)를 넘는 정확한 동점 0건.
- GPU: A p50 4.55 s / p95 5.89 s, B p50 7.92 s / p95 17.21 s, 최대 VRAM 할당 2,531 MiB / 예약 2,834 MiB. GPU 클럭이 자주 300 MHz대로 떨어짐(전력·발열 제한)이라 지연 편차가 큼.

## 원인 (상세는 최종 보고)
1. 주제는 맞지만 다른 기록(절차서, 다른 Deviation의 같은 문단, 요약 문서)이 위로 옴 — 문서 역할·정체성 구분 실패.
2. 식별자·메타데이터 질의에서 헤더 청크 점수가 0.97–0.98로 포화 (G016).
3. 합성 문서의 동일·유사 템플릿 문단 — B의 G012 Top 5 중 4개가 같은 청크 텍스트를 근거로 함.
4. Reranker 단독 순위가 BM25·Dense 합의 신호(RRF)를 버림.

## 파일
`common.py`(규칙), `export_candidates.py`(CPU, 후보 고정), `score_pairs.py`(CPU/GPU 점수), `compare_probe.py`(CPU/GPU 일치성), `evaluate.py`(CPU, Gold 평가).
원시 결과: `storage/rag/rerank/` (Git 제외). 단위 테스트 없음 — 해시·라벨 제외·Baseline 재현은 실행 중 검사.
