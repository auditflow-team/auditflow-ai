# X9 — X4-a / X8-c + bge-reranker-v2-m3 (오프라인, Dev24)

담당: 최윤지 · 2026-11-08 · 기준 커밋 `feb33fa` · **결과: Reranker 채택하지 않음 (두 검색 조건 모두 지표 하락)**

> 오프라인 실험입니다. 기존 검색 코드·X2 Reranker 코드·Gold·임베딩·인덱스는 바꾸지 않았습니다. LLM·Holdout 미사용.
> Reranker는 서비스 검색 경로(`rag_service.hits`, hybrid_doc N=50)에 연결되어 있지 않습니다.

## 설정 (`storage/rag/dev24/x9-config.json`, SHA-256 `4e15754297b169f034fd762ebb1854600d6a63465aed563493cf784f1b08ec63`)
- X2 방식 B 재사용: 고정 revision `953dc6f6…d41e`, (원 질의, 청크 `index_text`), 문서당 검색된 청크 최대 3개, 문서 점수 = max, 같은 텍스트 1회 채점
- 각 검색 조건의 문서 RRF 상위 20개만 재정렬, 21위 이후는 RRF 순서. 동점은 RRF 순서
- Reranker 질의: 두 조건 모두 원 사용자 질의
- GPU RTX 2050, float32, batch 16, TF32 off (`ai/rag_rerank/score_pairs.py` 그대로)
- 후보 파일 `x9-candidates.json` SHA-256 `f9ff622f…b4f4` (48 항목, 2,621 쌍 중복 제거 전)

## 결과 (Dev24, gold-overlay)
| 조건 | R@5 | R@10 | MRR@10 | nDCG@10 | HN@5 | HN@10 |
|---|---:|---:|---:|---:|---:|---:|
| X4-a 검색 | 0.7222 | 0.8819 | 0.6910 | 0.6979 | 11 | 16 |
| X4-a + Reranker | 0.6944 | 0.8438 | 0.5627 | 0.5886 | 11 | 18 |
| X8-c 검색 | 0.7639 | 0.9236 | 0.7049 | 0.7217 | 14 | 18 |
| X8-c + Reranker | 0.7153 | 0.8854 | 0.5988 | 0.6274 | 11 | 18 |

- 두 조건 모두 Reranker 후 MRR@10·nDCG@10이 유의하게 하락(bootstrap CI 상한 < 0).
- 공통: Top10 신규 진입 1(G015 DOC-037 19→7), 신규 누락 3(G010 DOC-091, G021 DOC-094, G027 DOC-073), 1위 정답 하락 7~8문항.
- X8-c의 이점은 Reranker 후에도 G029에서만 남음(R@10 1.0 유지).

원시 결과: `storage/rag/dev24/x9-{config,candidates,scores,full-rrf-order,dev24-eval}.json` (Git 제외).
