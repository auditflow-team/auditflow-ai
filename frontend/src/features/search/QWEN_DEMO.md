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
