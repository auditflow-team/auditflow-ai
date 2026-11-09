# Command Center 화면 (담당: 유수환)

전체 Action Item을 한눈에 보는 관제 화면입니다. **읽기 전용**이며 화면에서 아무것도 바꾸지 않습니다. 결정: 2026-11-09 유수환.

```
┌ ① 상태 파이프라인: 확인 대기 → 확정 → 배정 완료 → 수집 중 → 검증 중 → 검토 대기 → 감사 대기 (누르면 그 상태만)
│   주의: 응답 지연(1시간 초과) · 막힌 Error · 재배정 필요 (누르면 그 건만)
├ ② 필터: 감사관 → 담당자 → status → 응답 지연  +  Action Item 표 (행을 누르면 Back Room에서 그 건 선택)
└ ③ 최근 활동: 주요 업무 기록 20건
```

| 항목 | 규칙 |
|---|---|
| 누가 보나 | 전체 열람. 주 사용자는 Back Room Lead·QA Head. 역할에 따라 내용이 바뀌지 않음 |
| 갱신 | Action Item·Error·최근 활동 모두 15초마다 다시 읽음 (🔔 알림과 같은 주기). 경과 시간은 1분마다 다시 계산 |
| 응답 지연 | Back Room 카드 주황색과 **같은 기준** (`cardLogic.isOverdue`): `ASSIGNED`·`COLLECTING`·`QA_REVIEW`에서 1시간 초과 |
| Error 수 | 열린 Error Ticket을 **막힘(BLOCKING)**과 **경고(WARNING)**로 나눠 표시. 막힘이 하나라도 있으면 책임자 검토로 못 넘어가고, 경고는 진행을 막지 않음 |
| 정렬 | 재배정 필요 → 막힘 → 응답 지연 → 번호순 |
| 감사관 필터 | 번호 앞글자(A-01 → 감사관 A) |
| 최근 활동 | 추출, 배정, 담당자 변경, 증빙 제출, Error 생성, 책임자 결정, 공개 승인, 일정 확정, Front Room 문서 제시. 문서 열람·검색 같은 세부 기록은 제외 |
| 데이터 | `GET /action-items`, `GET /people`(유수환), `GET /error-tickets?open_only=true`, `GET /audit-events`(신예림 — 호출만) |

- 규칙 코드: [`frontend/src/features/command-center/logic.ts`](../frontend/src/features/command-center/logic.ts), 최근 활동 문구: [`activity.ts`](../frontend/src/features/command-center/activity.ts) — 테스트 `logic.test.tsx`
- Front Room 결과(통과·추가 요청 등, contracts §5-H)는 결과 API가 PROPOSED라 아직 표시하지 않습니다.
- 다음 작업: 화면 하단 캐릭터 애니메이션 (담당자가 Back Room에서 일하다 일정 시간이 되면 Front Room으로 걸어감, 별도 PR).
