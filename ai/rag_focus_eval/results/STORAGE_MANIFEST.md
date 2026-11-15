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
| `gpt_v2_1_pretest_20261115.json` | **실제 API** 사전 테스트 5건 (G049) | v2.1 | 10148 | `766d1379c5f57b9af8f45c82d0ec0e5e3ee10c9c0e4b5ebbdf9712bc5ebe8754` |
| `gpt_v2_1_pretest_review_20261115.csv` | 사람 검토표 (UNREVIEWED) | v2.1 | 5288 | `a9a7a65c1885bffdc13cab4c25981d507a36e0fff795ebf43da6112658b1dfdb` |
| `gpt_v2_1_1_pretest_20261115.json` | **실제 API** 사전 테스트 5건 (G049) | v2.1.1 | 9500 | `0e51ecd8337c54113649401d59ed71abc7e060f34eafc7debf32f6e7ad348271` |
| `gpt_v2_1_1_pretest_review_20261115.csv` | 사람 검토표 (UNREVIEWED) | v2.1.1 | 4453 | `909f973d206bfaa52e790afa015fe4d382c3273e64791dd9edcc8c59130793cc` |
| `gpt_v2_1_2_pretest_20261115.json` | **실제 API** 사전 테스트 5건 (G049, 되돌린 버전) | v2.1.2 | 9998 | `f998144d66e045b8e23986a3a738baca7e75384286301cf8009a0b620a2275df` |
| `gpt_v2_1_2_pretest_review_20261115.csv` | 사람 검토표 (UNREVIEWED) | v2.1.2 | 5229 | `c1f3316442a7286e9bc2d3e77f5944d62d9c12c214cd62ac9bbf972ab06fe03f` |
| `gpt_v2_1_1_pretest_b_20261115.json` | **실제 API** 사전 테스트 10건 (G054·G056) | v2.1.1 | 16272 | `42e2176a742b77c9faa38e0c664b87f1ba0f295f91373a91beb09f6a1981b09a` |
| `gpt_v2_1_1_pretest_b_review_20261115.csv` | 사람 검토표 (UNREVIEWED) | v2.1.1 | 7294 | `18a2b8aedf12b73d79f3ff8eed75d96e0546f6fced98d3424c0af020a7873083` |
| `gpt_v2_1_1_full_20261115.json` | **실제 API 전체 190건** | v2.1.1 | 240580 | `6315387e0d4147f6614589895fef2fcab7ab750d948b0e6e1dab1d7b63b7163b` |
| `gpt_v2_1_1_full_review_20261115.csv` | **사람 검토표 190행 (1,140칸 전부 UNREVIEWED)** | v2.1.1 | 107869 | `6ac28938e9bbe1f0c5f0448b13f94a248c89c6b377a7f158dd73f54d5097f3ac` |
| `offline_lowoverlap_ctx_20261115.json` | 오프라인: LOW_OVERLAP 9쌍 근거·머리글 문맥 (호출 없음) | v2.1.1 | 19722 | `142f4915375a956704ecb3a3df83a9028d3b8685763c559230acdc86e993996f` |
| `offline_c1_20261115.json` | 오프라인: 검증기 c1 첫 비교 (호출 없음, 실험 브랜치) | v2.1.1 | 179743 | `3bac6bd8609e5476c781bd466cbde32f9ec7faa2852961de1c96179e3fe7e82d` |
| `offline_validator_variants_20261115.json` | 오프라인: 검증기 v1·c1·c2·c3·v1b 비교·변형 반례 (호출 없음, 실험 브랜치) | v2.1.1 | 344546 | `4247a7257029394660678f9230368814bf0e2bdd736714468ecb5b7b805eaf68` |
| `gpt_v2_1_1_full_review_prioritized_20261115.csv` | **사람 검토표 190행 — 우선순위 정렬(P1 9·P2 34 먼저), 1,140칸 UNREVIEWED** | v2.1.1 | 119474 | `9426968f0fdcfa2c174824e327f8b388b278083ea4d7e51dc348ed3a6f747cdc` |
| `dry_run_v3_20261115.json` | dry-run (모델 호출 없음) | v3 | 175783 | `af0841bb27f682c2125a93d1e77d74112d00d16981d9f3744d091e3b50e195b2` |
| `gpt_v3_pretest_20261115.json` | **실제 API** 사전 평가 25건 (검증기 v3) | v3 | 77606 | `19dbab7a78b83ce66d2065cbcc0012e7fcd184ec3288b7a8900f530ffc336470` |
| `gpt_v3_pretest_review_20261115.csv` | 사람 검토표 (UNREVIEWED) | v3 | 40302 | `9075f52490391d233aa393abedc4bde042aa1af6b90b14d7f02a0d6a0b311130` |
| `gpt_v3_val31_pretest_20261115.json` | **실제 API** 사전 평가 25건 (검증기 v3.1) | v3 | 110491 | `a55f7b2a85ae48f5fc25b3837b0abdbc6fd9f4561b5c77ac4738dc5b36f07319` |
| `gpt_v3_val31_pretest_review_20261115.csv` | 사람 검토표 (UNREVIEWED) | v3 | 40970 | `2ac353cd4f18861830e0a11b9537eb54c5621239782209dcc11db64730acca9e` |
| `gpt_v3_full_20261115.json` | **실제 API 전체 190건 (검증기 v3.1, 모델 원출력 포함)** | v3 | 633715 | `6c21ceb420883f22b35122ff0865f406d6d71cb7441841d2df9891ebcdb68c8c` |
| `gpt_v3_full_review_20261115.csv` | **사람 검토표 190행 — 우선순위 정렬, 1,140칸 UNREVIEWED** | v3 | 218508 | `fe59fc671987895dcedd5f48ae9cd23c4276dfe615e1b32bb8bbe50c2eb5a9db` |
| `v3_review_pack_20261115.json` | 오프라인: v3 문장별 근거·검사 자료 (호출 없음) | v3 | 276161 | `8054d1d7200fda3886b20e806c7fd1fc2773285c4d3be9c8afc71204df7c1843` |
| `offline_v3x_20261115.json` | 오프라인: 검증기 v3.1·x1·x2·x3 비교·변형 반례 (호출 없음, 실험 브랜치) | v3 | 169266 | `129106c545962815bf473c2684954b32bdb8425b4a02b05dce9aa75e3fb0bccc` |
| `v3_summary_review_86_20261115.csv` | **사람 검토표 86문서(Gold 43 ∪ 화면 73) — 516칸 UNREVIEWED** | v3 | 177864 | `954437d58ac123c5aafca43186075cb47e358219b2a19d0d66fb2ebbc848eb1d` |
| `offline_v3s_20261115.json` | 오프라인: 검증기 v3.1·x1·x3·s0·s1 관계 대조 비교·변형 반례 M1~M11 (호출 없음, 실험 브랜치 v3s) | v3 | 220214 | `23864d4d319ce55e0dde3ca1d48fb4f8eb02fa1b60a25a38b8da00c5cdea150f` |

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
766d1379c5f57b9af8f45c82d0ec0e5e3ee10c9c0e4b5ebbdf9712bc5ebe8754  gpt_v2_1_pretest_20261115.json
a9a7a65c1885bffdc13cab4c25981d507a36e0fff795ebf43da6112658b1dfdb  gpt_v2_1_pretest_review_20261115.csv
0e51ecd8337c54113649401d59ed71abc7e060f34eafc7debf32f6e7ad348271  gpt_v2_1_1_pretest_20261115.json
909f973d206bfaa52e790afa015fe4d382c3273e64791dd9edcc8c59130793cc  gpt_v2_1_1_pretest_review_20261115.csv
f998144d66e045b8e23986a3a738baca7e75384286301cf8009a0b620a2275df  gpt_v2_1_2_pretest_20261115.json
c1f3316442a7286e9bc2d3e77f5944d62d9c12c214cd62ac9bbf972ab06fe03f  gpt_v2_1_2_pretest_review_20261115.csv
42e2176a742b77c9faa38e0c664b87f1ba0f295f91373a91beb09f6a1981b09a  gpt_v2_1_1_pretest_b_20261115.json
18a2b8aedf12b73d79f3ff8eed75d96e0546f6fced98d3424c0af020a7873083  gpt_v2_1_1_pretest_b_review_20261115.csv
6315387e0d4147f6614589895fef2fcab7ab750d948b0e6e1dab1d7b63b7163b  gpt_v2_1_1_full_20261115.json
6ac28938e9bbe1f0c5f0448b13f94a248c89c6b377a7f158dd73f54d5097f3ac  gpt_v2_1_1_full_review_20261115.csv
142f4915375a956704ecb3a3df83a9028d3b8685763c559230acdc86e993996f  offline_lowoverlap_ctx_20261115.json
3bac6bd8609e5476c781bd466cbde32f9ec7faa2852961de1c96179e3fe7e82d  offline_c1_20261115.json
4247a7257029394660678f9230368814bf0e2bdd736714468ecb5b7b805eaf68  offline_validator_variants_20261115.json
9426968f0fdcfa2c174824e327f8b388b278083ea4d7e51dc348ed3a6f747cdc  gpt_v2_1_1_full_review_prioritized_20261115.csv
af0841bb27f682c2125a93d1e77d74112d00d16981d9f3744d091e3b50e195b2  dry_run_v3_20261115.json
19dbab7a78b83ce66d2065cbcc0012e7fcd184ec3288b7a8900f530ffc336470  gpt_v3_pretest_20261115.json
9075f52490391d233aa393abedc4bde042aa1af6b90b14d7f02a0d6a0b311130  gpt_v3_pretest_review_20261115.csv
a55f7b2a85ae48f5fc25b3837b0abdbc6fd9f4561b5c77ac4738dc5b36f07319  gpt_v3_val31_pretest_20261115.json
2ac353cd4f18861830e0a11b9537eb54c5621239782209dcc11db64730acca9e  gpt_v3_val31_pretest_review_20261115.csv
6c21ceb420883f22b35122ff0865f406d6d71cb7441841d2df9891ebcdb68c8c  gpt_v3_full_20261115.json
fe59fc671987895dcedd5f48ae9cd23c4276dfe615e1b32bb8bbe50c2eb5a9db  gpt_v3_full_review_20261115.csv
8054d1d7200fda3886b20e806c7fd1fc2773285c4d3be9c8afc71204df7c1843  v3_review_pack_20261115.json
129106c545962815bf473c2684954b32bdb8425b4a02b05dce9aa75e3fb0bccc  offline_v3x_20261115.json
954437d58ac123c5aafca43186075cb47e358219b2a19d0d66fb2ebbc848eb1d  v3_summary_review_86_20261115.csv
23864d4d319ce55e0dde3ca1d48fb4f8eb02fa1b60a25a38b8da00c5cdea150f  offline_v3s_20261115.json
EOF
```
