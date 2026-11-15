# 원본 결과 백업 목록 (Git에 올리지 않는 파일)

> 요약·근거 원문·실제 GPT 응답이 들어 있어 커밋하지 않습니다. 원본 위치: 최윤지 PC `auditflow-ai/storage/rag/focus/` (`/storage`는 gitignore).
> 다른 PC로 옮길 때는 이 폴더를 통째로 복사하고 `sha256sum -c`로 확인합니다 (아래 표를 `<sha256>  <파일>` 형식으로).
> 기록 시각 2026-11-15. 이 표는 파일 이름·크기·해시만 담습니다.

| 파일 | 종류 | 프롬프트 | 바이트 | SHA-256 |
|---|---|---|---|---|
| `dry_run_20261114.json` | dry-run (모델 호출 없음) | v1 | 100077 | `db19f682fd0f29073859395d2457897efc750a293e7f208324507efaa80c9e42` |
| `gpt_pretest_20261115.json` | **실제 API** 사전 테스트 5건 | v1 | 5032 | `5cf9132a006afee5ff6c085d17fa4cd3edf2f46a569a1a65bd82a47de263c548` |
| `gpt_full_20261115.json` | **실제 API** 전체 190건 | v1 | 183713 | `e36747edd8905d8af9f3cb14d6459ad027b4b6bcf5d1ce40539f9d3fd74c8cfc` |
| `gpt_full_diag_20261115.json` | v1 출력의 오프라인 진단 (추가 호출 없음) | v1 | 124150 | `f2d542e51b8053e127929a496c6497500df9871840fbeef5e434a60bcdbea3fe` |
| `dry_run_v2_20261115.json` | dry-run (모델 호출 없음) | v2 | 147904 | `e209e3bdbaeb1a5d1b6c825494b67cf02e6e7530b04db570c031bd590a46e46c` |
| `gpt_v2_pretest_20261115.json` | **실제 API** 사전 테스트 5건 | v2 | 10392 | `ba486cf7e312e3cc9761390280d22ba4d6821ba077e6e9c5e9530997ad2f9713` |
| `gpt_v2_pretest_review_20261115.csv` | 사람 검토표 (전부 UNREVIEWED) | v2 | 5826 | `a74ca247aaa41cd425fbbfe3a862b958325afa5487569fca52ec1d0e8e202e67` |
| `dry_run_v2_1_20261115.json` | dry-run (모델 호출 없음) | v2.1 | 152705 | `852d0068399c033de9e913aa8b86e67e2031851041c0caf1bfa8986465b407e6` |

```bash
cd storage/rag/focus
sha256sum -c <<'EOF'
db19f682fd0f29073859395d2457897efc750a293e7f208324507efaa80c9e42  dry_run_20261114.json
5cf9132a006afee5ff6c085d17fa4cd3edf2f46a569a1a65bd82a47de263c548  gpt_pretest_20261115.json
e36747edd8905d8af9f3cb14d6459ad027b4b6bcf5d1ce40539f9d3fd74c8cfc  gpt_full_20261115.json
f2d542e51b8053e127929a496c6497500df9871840fbeef5e434a60bcdbea3fe  gpt_full_diag_20261115.json
e209e3bdbaeb1a5d1b6c825494b67cf02e6e7530b04db570c031bd590a46e46c  dry_run_v2_20261115.json
ba486cf7e312e3cc9761390280d22ba4d6821ba077e6e9c5e9530997ad2f9713  gpt_v2_pretest_20261115.json
a74ca247aaa41cd425fbbfe3a862b958325afa5487569fca52ec1d0e8e202e67  gpt_v2_pretest_review_20261115.csv
852d0068399c033de9e913aa8b86e67e2031851041c0caf1bfa8986465b407e6  dry_run_v2_1_20261115.json
EOF
```
