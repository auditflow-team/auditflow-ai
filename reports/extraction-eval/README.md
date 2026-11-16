# Action Item 추출 독립 평가 v1

> SIMULATION / NOT FOR REGULATORY USE — 합성 요청문으로 잰 값입니다.

ADR-016·017에는 "독립 평가 세트 측정: 미측정"이라고 적혀 있습니다. 개발 데이터(Dev38·X·K·H·T)와 최종 시험셋(G061–G110)이 모두 튜닝에 쓰였기 때문입니다.
이 폴더는 튜닝에 쓰지 않은 새 문항으로 현재 추출기를 확인한 기록입니다.

## 파일

| 파일 | 내용 |
|---|---|
| `new_cases_v1.json` | 새 문항 15개 + 정답표. 실행 전에 등록. sha256 `a5eada594b1ca5aa793d6506d4dce152b16a5e3875ec599ac1c90b34dc50d8bc` |
| `run_eval.py` | 실행기. 운영 추출 함수(`extract_action_items`)와 같은 비교 기준(`scripts/evaluate_extraction.py`: 개수·증빙 유형 순서·범위 3칸)을 씀. 저장소 코드는 바꾸지 않음 |
| `results/run_20261116_102517_gpt-4o-mini_v2.json` | 1차: 예전 코드(브랜치가 오래된 main 기준)로 실행된 기록 — 비교용 |
| `results/run_20261116_103041_gpt-5.4-mini_v3.json` | 2차: 최신 main `476f3c1` (현재 운영 설정) |

## 결과 (2026-11-16, 신예림 PC · Windows · 같은 네트워크, 문항 × 3회)

| 실행 | 모델 · 프롬프트 | 일치 | 3회 모두 통과 |
|---|---|---|---|
| 1차 | gpt-4o-mini · `action-item-extraction/v2` | 33/45 | 10/15 문항 |
| 2차 | gpt-5.4-mini · `action-item-extraction/v3` | **45/45** | **15/15 문항** |

- 2차 호출당 0.70~1.72초 (이 PC·네트워크에서 잰 값, 운영 응답 시간 아님).
- 1차 실패: N04(같은 자료 과분할·장비번호를 제품 칸에), N06(두 자료를 1건으로), N07(변경번호 누락), N12(과분할·빈 유형), N13(지시어 상속 1회 누락). 2차에서 모두 통과.
- 2차 N04·N12는 GPT가 3회 모두 2건으로 나눴고, 후처리 "같은 문장·같은 유형·같은 범위 합치기"(v2.1.1)가 1건으로 합쳐 정답이 됨 — GPT 단독 정답이 아님.

## 한계 (이 결과로 말할 수 없는 것)

- 15문항뿐입니다. 45/45는 "이 문항에서 실패하지 않았다"이지 실패율 0%가 아닙니다.
- 완전한 블라인드가 아닙니다. 작성자가 v3 프롬프트 규칙을 읽은 뒤 썼습니다(튜닝 데이터 문장은 쓰지 않음, N06·N07만 테스트 시나리오 문장 그대로).
- 개수·증빙 유형·범위만 비교합니다. 제목·설명 문구, request_text v3(검색어 분리), 검색 결과(E2E)는 재지 않았습니다.
- "지시어 없는 식별자 상속"(ADR-017 알려진 오류)은 이 문항에 없습니다.

## 다시 실행

저장소 최상위 폴더, 패키지가 설치된 Python 환경에서 실행합니다(Docker 컨테이너에는 `tests/`·`reports/`가 없어 안 됨).

```powershell
.\.venv\Scripts\python.exe reports\extraction-eval\run_eval.py --selftest   # 키 없이, 정답표·후처리 점검 (15/15)
.\.venv\Scripts\python.exe reports\extraction-eval\run_eval.py --runs 3     # 실제 GPT (OPENAI_API_KEY 필요)
```

외부(OpenAI)로 가는 것은 시스템 프롬프트와 이 파일의 합성 요청문뿐입니다(contracts §0-3). 문서 본문은 보내지 않습니다.
결과를 본 뒤 정답표를 바꾸지 않습니다. 바꿔야 하면 `new_cases_v2.json`으로 새로 등록합니다.
