# X7 STEP 2 — Full-document Pointwise LLM Reranking 파일럿 (오프라인)

담당: 최윤지 · 2026-11-08 · 기준 커밋 `feb33fa` · **3문항 파일럿 완료. 전체 30문항 미실행**

> 질의 시점 LLM 관련성 판단은 ADR-004의 LLM 허용 용도 밖입니다. ADR 변경 없이 **오프라인 실험으로만** 승인되었습니다.
> 결과는 DB·인덱스에 쓰지 않고, 적격성으로 쓰지 않으며, Rule Engine·Release Gate에 전달하지 않습니다.
> 서비스 코드·DB·PDF·인덱스·임베딩·X6 코드는 바꾸지 않았고 이 모듈은 어디서도 import되지 않습니다. Holdout 미사용.

## 고정값
- `storage/rag/x7/freeze.json` SHA-256 `a1bcd8802e1ac9e46a96d0b6a7104be051c268dbfd8497e0a97937c318740bd5` (프롬프트 `x7-pointwise-v1`, 규칙 `x7-rules-v1`)
- 질문 선정: 동결 후 `random.Random(0).sample(dev 30, 3)` → G013, G025, G028
- 입력 `pilot-inputs.json` SHA-256 `e8259be53a3e…c9c937`: X4-a 전체 union 219건(97개 고유 문서), 문서별 PDF 전체 페이지 원문
- `gpt-4o-mini-2024-07-18`, temperature 0, max_completion_tokens 400, 동시 5, 오류·검증 실패는 1회 재시도 후 RRF 위치 유지

## 결과 (파일럿 3문항 — 실행 가능성·오류 진단용, 전체 성능 대표 아님)
| 3문항 macro | Recall@5 | Recall@10 | MRR@10 | nDCG@10 | HN@10 합 |
|---|---:|---:|---:|---:|---:|
| X4-a | 0.7778 | 0.8889 | 0.7333 | 0.7349 | 3 |
| LLM pointwise | 0.8889 | 0.8889 | 0.7778 | 0.7609 | 3 |

- 호출 219 / 성공 219 / 오류 0 / 재시도 2. 입력 749,635 토큰(캐시 272,640), 출력 19,029. 비용 $0.1034(목록 가격 기준). 전체 115.8 s.
- 인용 119개: 공백 제거 일치 105(88.2%), 공백 축약 일치 94. 불일치 14 = 페이지 번호 오류 9 + 문서 내 미발견 5(표 칸 결합 추정).
- 관찰된 오류: 템플릿이 같은 형제 기록 과대 평가(G028 DOC-102·088·101 등급 3), 부정 표현 잘라 읽기(G025 DOC-037),
  비교 질문을 문서 하나씩으로는 판단 못함(G013 대부분 등급 1).

원시 결과: `storage/rag/x7/{pilot-run.json, pilot-eval.json, cache/}` (Git 제외).
