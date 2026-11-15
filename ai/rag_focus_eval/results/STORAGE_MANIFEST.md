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
| `v3_claude_eval_20261115.csv` | **Claude Code LLM 판정 87문서 (사람 검토 아님)** — 5기준·최종·검증기 분류 | v3 | 102925 | `55f5aea6b7b1f55dda7d02ee49b459eb204973411fac8930743ce98487b5ba53` |
| `v3_claude_eval_20261115.json` | 같은 판정 + 집계 (LLM 판정) | v3 | 156816 | `59905da2c4338a13b70aba4bc7a3a932597b23d44f8f6930d31c5b1185ab52f3` |
| `v3_claude_eval_20261115.md` | 같은 판정 보고서 (LLM 판정) | v3 | 10066 | `aced4a8f0e3d4369ebc4dea426739a068cb84c456f8f6270df63c501103605d2` |
| `v4_role_label_sheet_20261115.csv` | v4 문서 역할 라벨 시트 190행 — `human_role` 전부 UNREVIEWED (참고 칸: v3 상태·Claude 판정) | v4 설계 | 36342 | `9b996a214fa0f7c6ced4634d3cbfed1c8a89e3f95a859cd9b64a5c09fa1215f0` |
| `v4_frozen_prompts_20261115.jsonl` | **v4 동결 입력** — 190문서 렌더링 입력의 SHA-256·글자 수·줄 수·페이지 범위·DocRef (본문 없음, 호출 없음) | v4 | 70394 | `53449973b5ead0daf4296619d63c2b176b39300f021e95967818a09dcbee9935` |
| `offline_v3_with_v4_rules_20261115.json` | 오프라인: v3 원출력 + v4 규칙 1차 (과차단 4건 발견 → 규칙 수정 전, 보존용) | v3→v4 | 20139 | `b7763d0318e7d3a78ebee0c1160b5a17cbc9b66b8327435cf9bc9c31fa3da2ca` |
| `offline_v3_with_v4_rules_20261115_r2.json` | 오프라인: v3 원출력 + v4 규칙 최종(검증기 focus-validator-v4.0) | v3→v4 | 18758 | `66a86f1191c3f057af0f4297c400a55ad9dfd9495485f9cd090d6c51e32f2bda` |
| `v4metrics_gpt_v3_baseline_20261115.json` | GPT v3 저장 응답을 v4 지표로 재채점 (역할 없음 → ANSWERED=TARGET_RECORD) | v3 | 8623 | `7c6b63b6ed754dd64fda54356987e1f6aa6723bdc966319ce3dbc2b86b2abd65` |
| `gpt_v4_pretest_20261115.json` | **실제 API** v4 사전 테스트 15건 (5회차, $0.0682, 모델 원출력 포함) | v4 | 52925 | `a5ebf67fcd4e451eef84d3c4b8047f735abf6576d4f0cd5548d21fd0d41c9b1c` |
| `gpt_v4_full_20261115.json` | **실제 API v4 전체 190건** (5회차, $0.8631, 모델 원출력·문장별 출처 포함) | v4 | 558467 | `7e395920dc049e959ca5ec4c087e5f0a03a1ff6809d4aa9cb8d816828fcde602` |
| `gpt_v4_judge_sheet_20261115.csv` | v4 판정표 50행 (화면 표시 문서, 판정 칸 UNREVIEWED) | v4 | 53386 | `6e882468163f93b7d89d39c019769c19d9fc92791f1b8e8f072d80df4bb12188` |
| `gpt_v4_judge_claude_20261115.csv` | v4 판정표 50행 — **Claude Code LLM 잠정 판정** (사람 검토 아님) | v4 | 58098 | `b4e0e6960b73d7fabd74b893ae1aa7bd31d2dcfd4ef3c931a2f8e9b30bfcf649` |
| `gpt_v4_judge_metrics_20261115.json` | 위 판정표의 지표 (LLM 잠정) | v4 | 1456 | `1aa758d11c6103e032ed18c66e93cffd8792c002eaad7b2bbbdb618647d66f6d` |
| `offline_v4_abc_candidate1_20261115.json` | 오프라인: GPT v4 원출력 + A/B/C 서버 후보 abc-candidate-1 (호출 없음, 근거 줄 원문 포함) | v4 | 261411 | `fc04159909c51f71c25155adb9c24dc17687e854800ebb2e0b27aa891aefab7d` |
| `offline_v4_abc_judge_claude_20261115.json` | 위 후보·v4.0의 A/B/C 7범주 판정 — **Claude Code LLM 잠정 판정** | v4 | 36355 | `86d6e9152588cb762c5b8817de19ed01a675967f15abcb7628947d0460a654b3` |
| `simple_frozen_prompts_20261115.jsonl` | **Simple 동결 입력** — 190문서 렌더링 입력 SHA-256·크기 (본문 없음, 호출 없음) | simple | 70394 | `1ed65351de58fe0e75162761b093a552d2eca612c135c9b8602cf1ed8b620817` |
| `offline_simple_proxy_from_v4_20261115.json` | 오프라인 프록시: v4 원출력 문장 + simple 검증기 (호출 없음, 참고용) | simple | 301889 | `e8edde05a8a9af1ca253d7fa8b8e6a8242c97eed14fd993dfadb09f45d81ca2d` |
| `gpt_simple_pretest_20261115.json` | **실제 API** simple 사전 테스트 15건 (6회차, $0.0519, 모델 원출력 포함) | simple | 48242 | `e1743a6ba7c7b466222214e88bfa15a83cc2c0a7b24d409a406fad00682eb35f` |
| `gpt_simple_pretest_val11_20261115.json` | simple 사전 테스트 원출력을 검증기 1.1로 재검증 (호출 없음) | simple | 50165 | `2f05854fed970dbb3b86d4b84b7b822b1780729ce38168c71354114942e1e150` |
| `gpt_simple_full_20261115.json` | **실제 API simple 전체 190건** (6회차, $0.6581, 검증기 1.1, 모델 원출력 포함) | simple | 542723 | `93c9b28971d5ff5139f549f12a79253ed310749571109d50f6d8e6b8f6b88873` |
| `gpt_simple_judge_claude_20261115.csv` | simple 요약 137건 판정 — **Claude Code LLM 잠정 판정** | simple | 21381 | `84a23e19c1fdde2c5eae7f84a4a9c3c5dc8e3969ec951f665d26e724c6da3924` |
| `gpt_simple_judge_metrics_20261115.json` | 위 판정의 지표 (LLM 잠정) | simple | 789 | `6bd92c881a672d4317b09098d11565c643176919bc63bc41dce0ef2ce6066c8e` |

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
55f5aea6b7b1f55dda7d02ee49b459eb204973411fac8930743ce98487b5ba53  v3_claude_eval_20261115.csv
59905da2c4338a13b70aba4bc7a3a932597b23d44f8f6930d31c5b1185ab52f3  v3_claude_eval_20261115.json
aced4a8f0e3d4369ebc4dea426739a068cb84c456f8f6270df63c501103605d2  v3_claude_eval_20261115.md
9b996a214fa0f7c6ced4634d3cbfed1c8a89e3f95a859cd9b64a5c09fa1215f0  v4_role_label_sheet_20261115.csv
53449973b5ead0daf4296619d63c2b176b39300f021e95967818a09dcbee9935  v4_frozen_prompts_20261115.jsonl
b7763d0318e7d3a78ebee0c1160b5a17cbc9b66b8327435cf9bc9c31fa3da2ca  offline_v3_with_v4_rules_20261115.json
66a86f1191c3f057af0f4297c400a55ad9dfd9495485f9cd090d6c51e32f2bda  offline_v3_with_v4_rules_20261115_r2.json
7c6b63b6ed754dd64fda54356987e1f6aa6723bdc966319ce3dbc2b86b2abd65  v4metrics_gpt_v3_baseline_20261115.json
a5ebf67fcd4e451eef84d3c4b8047f735abf6576d4f0cd5548d21fd0d41c9b1c  gpt_v4_pretest_20261115.json
7e395920dc049e959ca5ec4c087e5f0a03a1ff6809d4aa9cb8d816828fcde602  gpt_v4_full_20261115.json
6e882468163f93b7d89d39c019769c19d9fc92791f1b8e8f072d80df4bb12188  gpt_v4_judge_sheet_20261115.csv
b4e0e6960b73d7fabd74b893ae1aa7bd31d2dcfd4ef3c931a2f8e9b30bfcf649  gpt_v4_judge_claude_20261115.csv
1aa758d11c6103e032ed18c66e93cffd8792c002eaad7b2bbbdb618647d66f6d  gpt_v4_judge_metrics_20261115.json
fc04159909c51f71c25155adb9c24dc17687e854800ebb2e0b27aa891aefab7d  offline_v4_abc_candidate1_20261115.json
86d6e9152588cb762c5b8817de19ed01a675967f15abcb7628947d0460a654b3  offline_v4_abc_judge_claude_20261115.json
1ed65351de58fe0e75162761b093a552d2eca612c135c9b8602cf1ed8b620817  simple_frozen_prompts_20261115.jsonl
e8edde05a8a9af1ca253d7fa8b8e6a8242c97eed14fd993dfadb09f45d81ca2d  offline_simple_proxy_from_v4_20261115.json
e1743a6ba7c7b466222214e88bfa15a83cc2c0a7b24d409a406fad00682eb35f  gpt_simple_pretest_20261115.json
2f05854fed970dbb3b86d4b84b7b822b1780729ce38168c71354114942e1e150  gpt_simple_pretest_val11_20261115.json
93c9b28971d5ff5139f549f12a79253ed310749571109d50f6d8e6b8f6b88873  gpt_simple_full_20261115.json
84a23e19c1fdde2c5eae7f84a4a9c3c5dc8e3969ec951f665d26e724c6da3924  gpt_simple_judge_claude_20261115.csv
6bd92c881a672d4317b09098d11565c643176919bc63bc41dce0ef2ce6066c8e  gpt_simple_judge_metrics_20261115.json
EOF
```

저장 폴더 전체 체크섬(37개 파일, 2026-11-15 20:30): `storage/rag/focus/SHA256SUMS_20261115.txt` (SHA-256 `289d6db7d03687ca5ec93c15bf0686828d985e2e17eef86c3b340b49f317c43f`). 확인: `cd storage/rag/focus && sha256sum -c SHA256SUMS_20261115.txt`
