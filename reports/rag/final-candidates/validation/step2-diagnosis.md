# STEP 2 실행 전 확인

- 원인: Docker Desktop은 실행 중이나 기존 `auditflow-rag-step1`은 2026-11-11 정상 종료 상태.
  저장된 포트 바인딩은 127.0.0.1:55434 → 5432. 포트 변경·인증 오류가 원인이 아님.
- 처리: 기존 종료 컨테이너만 `docker start`로 기동. 재생성·새 DB·마이그레이션·재적재 없음.
- 다른 세션: `auditflow-aiv` Compose, 별도 볼륨과 55481 포트. 수정/중단 없음.
- 코퍼스: 109문서, 1393청크, E16 input/document-version 지문·모델 태그 일치.
- PostgreSQL 16.15, pgvector 0.8.7. SELECT와 읽기 전용 세션만 사용.
- GPU: RTX 4070 Laptop, 여유 7939MiB, 이용률 0%, 별도 모델 compute process 없음(ChatGPT.exe만 관찰).
- 보안: 평가 process tracing=false, OTEL disabled, HF offline. 접속 문자열 전체는 파일/PR에 기록하지 않음.
- 최초 CLI는 Scope dict→pair 경계 오류로 모델·검색·실행 시작 영수증 생성 전에 중단.
  기존 알고리즘을 바꾸지 않고 경계 변환만 수정하고 신규 비어 있지 않은 Scope Fixture로 확인.
- 기존 95개 준비 테스트를 반복하지 않음. 최종 데이터는 개발 Fixture로 사용하지 않음.

2차 원문: A4는 같은 시험셋과 request_text 고정을 지정하지만 엑셀 query를 감사 요청 원문으로
간주하는 필드 매핑을 명시하지 않습니다. contracts §0-3의 외부 GPT 허용 입력은 감사 요청문입니다.
이 두 조항 사이의 query→raw_text 동일성 근거가 아직 없어 자동 대체하지 않습니다.
별도 원문 파일을 반드시 요구하는 것이 아니라, 해당 query가 원문이라는 기존 근거/담당자 확인이 필요합니다.
