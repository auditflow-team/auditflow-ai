# RAG 성능 통합 보고서

> SIMULATION / NOT FOR REGULATORY USE · 초안(저장소 미커밋). 검색 영역 담당은 최윤지입니다. 커밋 위치·방식은 담당자와 합의한 뒤 정합니다.

| 파일 | 역할 | 수정 방법 |
|---|---|---|
| `ingest.py` | 원본 결과 파일(git)에서 수치를 읽어 `data/experiments.json` 생성. 같은 설정의 중복 측정값 대조, 기준선 E0 대조, 통계 계산 검증 | 새 실험은 `SOURCES`·`CONFIGS`에 **추가만** |
| `data/experiments.json` | 누적 실험 데이터 (자동 생성, 손으로 고치지 않음) | `ingest.py` 실행 |
| `data/decisions.json` | 사람이 내린 판단: 추천 분류·이유·다음 실험 | 판단이 바뀌면 수정 + 이력 기록 |
| `data/changelog.json` | 보고서 갱신 이력 (과거 항목 수정·삭제 금지) | 끝에 추가 |
| `build_report.py` | 위 세 파일 → `rag_performance_report.html` (외부 의존 없는 단일 파일) | — |

## 갱신 절차 (저장소 루트)

```bash
python3 reports/rag/ingest.py
```

```bash
python3 reports/rag/build_report.py
```

- `ingest.py`가 불일치를 찾으면 종료 코드 1로 멈춥니다. 원인을 확인하기 전에는 보고서를 갱신하지 않습니다.
- 기준선(`RAG-B0`)은 바꾸지 않습니다. 새 기준선이 필요하면 ADR로 결정한 뒤 새 ID로 추가합니다.
- 측정하지 않은 지표는 넣지 않습니다(보고서에 '미측정'으로 표시).
- 비교 조건(평가셋·코퍼스·평가 방식)이 다르면 같은 표에 섞지 않고 별도 셋 키로 넣습니다.
