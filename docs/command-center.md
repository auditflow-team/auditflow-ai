# Command Center 화면 (담당: 유수환)

전체 Action Item을 한눈에 보는 관제 화면입니다. **읽기 전용**이며 화면에서 아무것도 바꾸지 않습니다. 결정: 2026-11-09 유수환.

```
┌ ① Action Item 대시보드 (2026-11-11 개편, 스크롤 없이 한 화면)
│   (2026-11-16 배치) 왼쪽 = 네모 칸, 오른쪽 = 단계별 진행. 숫자 옆 단위 '건'은 쓰지 않음
│   [왼쪽 위] 큰 숫자 4개: 전체 접수 · 1시간 넘게 경과(응답 지연) · 막힌 Error · 재배정 필요
│   [왼쪽 아래] Front Room 결과: 감사 완료(마지막 결과 Pass+Fail) · PASS · FAIL 2×2[ALL · CONSIDERING(분류 전) / MINOR · MAJOR]
│   [오른쪽] 단계별 진행: ①확인 대기 → ②배정 완료 → ③보완 중(↩ 되돌아온 건) → ④검토 중 → ⑤QA 검토 → ⑥일정 수립 중 → ⑦감사 대기 중
│     한 줄 = 번호 · 이름 · 전체 대비 막대 · 캐릭터 · 건수. 건이 있는 단계는 강조, 0건은 흐리게. 설명은 화면에 쓰지 않고 마우스를 올리면 보임
│     ※ Minor/Major 분류 기능은 아직 없음(contracts §5-H 범위 밖) → 지금 Fail은 모두 CONSIDERING, MINOR·MAJOR는 '—'
├ ② Error item: 열린 Error가 있는 건 수 (한 건은 한 번만) + 사유 7가지를 모두 나열한 사유별 건수 (0건 포함)
└ ③ 사무실 현황 애니메이션 (기존 그대로)
※ 2026-11-11: Action Item 표·필터와 최근 활동은 이 화면에서 뺐습니다 (건별 처리는 Back Room). 왼쪽 메뉴에서 Command Center를 맨 위로
```

| 항목 | 규칙 |
|---|---|
| 누가 보나 | 전체 열람. 주 사용자는 Back Room Lead·QA Head. 역할에 따라 내용이 바뀌지 않음 |
| 갱신 | Action Item·Error 모두 15초마다 다시 읽음 (🔔 알림과 같은 주기). 경과 시간은 1분마다 다시 계산 |
| 응답 지연 | Back Room 카드 주황색과 **같은 기준** (`cardLogic.isOverdue`): `ASSIGNED`·`COLLECTING`·`QA_REVIEW`에서 1시간 초과 |
| Error 수 | 열린 Error Ticket을 **막힘(BLOCKING)**과 **경고(WARNING)**로 나눠 표시. 막힘이 하나라도 있으면 책임자 검토로 못 넘어가고, 경고는 진행을 막지 않음 |
| 데이터 | `GET /action-items`, `GET /people`(유수환), `GET /error-tickets?open_only=true`, `GET /audit-events`(신예림 — 호출만) |

- 규칙 코드: [`frontend/src/features/command-center/logic.ts`](../frontend/src/features/command-center/logic.ts), 최근 활동 문구: [`activity.ts`](../frontend/src/features/command-center/activity.ts) — 테스트 `logic.test.tsx`
- Front Room 결과(통과·추가 요청 등, contracts §5-H)는 결과 API가 PROPOSED라 아직 표시하지 않습니다.
- 대시보드 숫자 규칙: [`dashboard.ts`](../frontend/src/features/command-center/dashboard.ts) — 테스트 `dashboard.test.tsx`. 사유 이름은 Back Room Error 탭과 같은 한글이고 순서·설명은 아래와 같습니다. 세기만 하고 판정하지 않습니다. Front Room Fail은 Error가 아니라 Front Room 결과라 여기 넣지 않습니다.

| 사유 | 코드 | 설명 |
|---|---|---|
| 누락 | `DOC_MISSING` | 필수 증빙·원자료가 빠짐 |
| 구버전 | `WRONG_VERSION` | 최신 승인본이 아닌 이전 버전 |
| 범위 불일치 | `SCOPE_MISMATCH` | 제품·Lot·변경번호가 이 건과 다름 |
| 미승인 | `UNAPPROVED` | 승인 전 검토본·초안 |
| 공개 제한 | `RESTRICTED` | 내부 전용 · 감사 공개 불가 |
| 확인 필요 | `POTENTIAL_GAP` | 규칙으로 판단 못 함 · 사람이 확인 (경고) |
| ETC | `OTHER` | 사람이 만든 티켓 (책임자 반려 · 문제 보고) |

## ④ 사무실 현황 (하단 애니메이션, 2026-11-09 유수환 결정)

위에서 내려다본 열린 사무실입니다. 누가 어디서 무엇을 하는지는 **실제 데이터**로 정해지고, 15초마다 다시 읽습니다(최대 15초 늦게 반영). 서버가 바로 밀어 주는 방식(SSE)은 없습니다.

```
BACK ROOM (나무 마루 · 1인 1책상)  복도 (체크 타일 · 입장 대기)  FRONT ROOM (파란 카펫 · 감사관마다 테이블)
 담당자·책임자 책상에서 일함   →   일정 10분 전 T-10…T-1  →  시작~끝: 감사관과 마주 앉아 제시
                               ←────────── 끝나면 자기 책상으로 복귀 ──────────
```

| 항목 | 규칙 (`features/office-floor/scene.ts`) |
|---|---|
| 책상 | 활성이면서 ASSIGNEE 또는 REVIEWER 역할이 있는 사람마다 1개 (담당자 먼저 이름순). 화면 너비에 맞춰 줄을 바꿈 |
| 감사관 | 세션의 감사관마다 Front Room 테이블 1개 (코드순). 말풍선: 리뷰 중 / 다음 일정 시각 / 대기 |
| 복도 | 그 사람이 담당자인 `CONFIRMED` Action Item 일정이 **10분 이내**로 남으면 복도에서 대기 (`입장 대기 T-n`). 스케줄러 T-10 알림과 같은 시점 |
| Front Room | 일정 시작~끝 사이에는 그 감사관 테이블에서 제시 (`… 제시 중`) |
| Back Room 말풍선 | 담당자: 가장 급한 1건 + "외 n건" (수집 중 → 배정됨 → 검증 중 → 검토 대기 → 감사 대기 순). 책임자: 검토 대기 건이 있으면 "검토 중" |
| 몸 색 | 일하는 중(수집·배정) 초록 · 대기 연초록 · 책임자 남색 · 이동·제시 주황 · 감사관은 모자와 줄무늬 · 수집 중이면 서류 상자 |
| 움직임 | 책상 옆으로 비켜 → 아래쪽 큰 통로 → 가로 → 자리. 말풍선이 겹치면 위로 비켜 서고 가는 선으로 이어짐. "동작 줄이기" 설정이면 걷지 않고 바로 자리만 바뀜 |
| 시연 재생 | **MOCK 모드에서만.** 가장 이른 일정의 12분 전부터 1초에 1분씩 돌려 봄. 실제 모드는 실제 시각만 씀 |
| 데이터 | `GET /schedule-slots?status=CONFIRMED`, `GET /audit-sessions/{id}/auditors`(유수환) + 위의 Action Item·인원 |

- 캐릭터는 팀 PPT 디자인을 SVG로 그렸고, 외부 그림 파일은 쓰지 않습니다.
- **배경 그림 (2026-11-16 유수환 결정)**: 남색 바깥 벽으로 방 세 개를 나누고, 방마다 위쪽 벽 띠를 그립니다 — Back Room 책장·창문·화이트보드·시계·서류함·상자, 복도 자판기·정수기·커피 선반·시계·냉장고, Front Room 출입 카드 리더·그림 액자·책장. 방 사이 문은 큰 통로 높이에 있습니다. 책상에는 의자(자리에 있으면 남색, 비면 회색)·서류·노트북(일하는 중이면 깜빡임)을 두고, 사람은 책상 뒤에 앉아 보입니다. Back Room 마지막 줄 오른쪽에서 두 번째 칸이 비면 복합기를 둡니다. Front Room은 제시하는 사람의 분홍 안락의자 · 테이블 · 감사관 의자. 화면이 좁으면 소품 일부를 빼고 테이블·벤치 폭을 줄입니다. 소품 코드: `features/office-floor/decor.tsx` (움직임·위치 규칙은 바뀌지 않음)
- 고정 일정(투어·인터뷰)과 휴식은 담당자 이동에 쓰지 않습니다 (`ACTION_ITEM` 칸만).

### 모든 화면 하단의 한 줄 현황 (2026-11-10)

화면 맨 아래 "BACK ROOM · 복도 · FRONT ROOM" 줄(`features/room-status/RoomStatusBar.tsx`)도 **위와 같은 `scene.ts` 결과**를 씁니다. 그래서 애니메이션과 한 줄 현황이 같은 위치·같은 문구를 보여 줍니다.

- 우리 쪽 사람(담당자·책임자)만 보이고, 감사관은 넣지 않습니다 (늘 Front Room)
- 복도는 주황 테두리(`… 입장 대기 T-n`), Front Room은 초록 테두리(`… 제시 중`)
- Command Center와 같은 조회(queryKey)라 그 화면에서는 요청이 늘지 않고, 다른 화면에서도 15초마다 다시 읽습니다
- **Command Center에서는 이 줄을 숨깁니다** (2026-11-11 유수환 결정). 같은 내용을 ④ 사무실 현황(그림)으로 이미 보여 주기 때문입니다 (`AppLayout.tsx`의 `HIDE_ROOM_BAR`)
- 예전 MOCK 고정 목록(`MOCK_PEOPLE`)은 지웠습니다. MOCK 모드에서는 애니메이션과 같은 MOCK 일정(`office-floor/data.ts`)을 씁니다
