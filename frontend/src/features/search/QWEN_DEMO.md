# 문서별 Qwen 요약 로컬 데모

```powershell
cd frontend
npm run dev -- --config vite.qwen-demo.config.ts
```

`http://127.0.0.1:5198/qwen-preview`에 접속한다. 현재 React App의 DEV 전용 경로이며,
수정한 실제 `QuickTop5`·`DocumentAnswerSummary`·`InlinePdf`를 사용한다.
production 빌드에는 데모 진입점·저장 응답 chunk를 포함하지 않는다.

데이터는 `__fixtures__/simple-http-responses.json`의 실제 HTTP E2E 응답 4건이다.
원본은 `storage/final-integration-20261116/http-{dates,stability,absent,ds}.json`이며,
fixture의 `source_sha256`에 원본 파일 해시를 보존했다. 요약·출처를 새로 만들거나 재작성하지 않는다.

화면 상단에 DEMO DATA를 표시한다. 문서 순위·카드·PDF 버튼은 실제 컴포넌트 그대로다.
요약은 같은 DocRef(ID·버전·SHA)의 claim만 연결하며, 공백 차이 외에 정확히 같은 문장만 중복 제거한다.
서로 다른 문장은 첫 문장 뒤에 임의로 합치지 않고 '전체 보기'로 모두 펼칠 수 있다.
출처는 연결된 claim의 citation만 사용하고, PDF는 로컬 원본의 SHA가 일치할 때 해당 페이지로 연다.

이 전용 서버는 loopback만 바인딩하고 `/api/*`를 차단한다. 데모의 미리 검사와 제출은 비활성화된다.
운영 서버·DB·Qwen/Jev/GPT를 호출하지 않는다. 기본 Vite 설정과 일반 앱 경로의 API 동작은 변경하지 않는다.
NO_RELATED·검증 실패 문서는 API에 반환된 claim이 없으므로 원래 카드만 표시한다.
프론트에서 새로운 관련성 판단을 수행하지 않으며, 모델의 알려진 관련성 오류는 그대로 남는다.

## 최종 표시·fallback

Top5 위에는 요청 원문·검색 요청문·별도 AI 패널·요약 실패 안내를 반복 표시하지 않는다.
선택된 Action Item의 기존 문맥을 사용하고, 요약은 해당 문서 카드 안에만 추가한다.
출처 줄은 페이지·소제목만 표시하며(예: `출처: 4페이지 · 8. 검토·승인`, 여러 출처는 ` / `로 구분) 문서 제목은 검색 `hit.title` 그대로다.
소제목은 검증된 citation의 `section_path` 값을 그대로 쓰며, 소제목이 없는(`section_path: null`) 검증된 citation은
페이지 번호만 표시한다(예: `출처: 1페이지`). 프론트에서 소제목을 추측하거나 대체 문구로 채우지 않는다.

- DS / NO_EVIDENCE / Qwen UNAVAILABLE: 기존 Top5 카드만 유지
- 일부 claim/citation 형식 오류: 해당 쌍만 제외하고 나머지 정상 문서 요약 유지
- 전체 요약 형식/출처 오류: 요약·출처 모두 숨기고 검증된 Top5 유지
- 검색 hit·Action Item·scope 등 기본 검색/권한 문맥 오류, HTTP 검색 실패: 기존 검색 오류 처리 유지
- 요약 상태와 무관하게 정상 검색의 PDF·미리 검사·제출 흐름 유지

엄격한 API 계약 검증기는 유지하고, 화면용 선택적 요약 검증 경계에서만 검증된 검색 결과와
정상 claim/citation 쌍을 분리한다. 새 요약이나 출처를 만들지 않고 원래 문장만 보존한다.
실패 사례는 저장된 실제 Stability 응답(일부 보류)과 NO_EVIDENCE 응답(전체 보류)으로 확인한다.

현재 `/auto-search`와 `/search/answer`는 서버가 Qwen 처리를 끝낸 뒤 Top5와 요약을 한 JSON으로
반환한다. 따라서 기존 계약을 유지하면서 프론트만으로 Top5 선표시는 불가능하다.
별도 `/search` 병렬 호출·재검색·API 분리·스트리밍 변경은 하지 않는다. 요청 중 로딩은 유지된다.
HTTP 200 응답 안의 요약 실패는 검색 실패로 취급하지 않지만, 응답 자체의 네트워크 실패는
프론트만으로 검색 단계와 요약 단계 중 어디서 실패했는지 판별할 수 없다.
