#!/bin/sh
# Document Focus v4 실행 명령 (실험 전용). SIMULATION / NOT FOR REGULATORY USE.
# 사용: sh ai/rag_focus_eval/v4/run_v4.sh <단계>   (저장소 루트에서, PYTHONPATH에 ai·backend)
# 단계: check | gpt-pretest | gpt-full | qwen-pretest | qwen-full | score
# GPT 단계는 팀 승인(외부 전송 예외 5회차) 후에만. EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER=approved 는 이 프로세스에만 설정.
set -eu
IN=ai/rag_focus_eval/data/focus_eval_input_v1.json
FROZEN=storage/rag/focus/v4_frozen_prompts_20261115.jsonl
OUT=storage/rag/focus
CLI="python -m rag_focus_eval.v4.cli_v4"
PRETEST="G054#1,G088#2,G104#1"   # 불일치(CAPA)·구버전·Lot 코드 유형 (15문서)

case "${1:-}" in
  check)
    sha256sum -c ai/rag_focus_eval/v4/FREEZE_SHA256SUMS
    echo "53449973b5ead0daf4296619d63c2b176b39300f021e95967818a09dcbee9935  $FROZEN" | sha256sum -c
    $CLI contract | grep '"contract"'
    ;;
  gpt-pretest)
    EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER=approved $CLI run --backend openai --input $IN --frozen-prompts $FROZEN \
      --only "$PRETEST" --price-in 0.75 --price-out 4.5 --budget-usd 0.5 \
      --out $OUT/gpt_v4_pretest_20261115.json --label gpt-5.4-mini-v4-pretest
    ;;
  gpt-full)
    EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER=approved $CLI run --backend openai --input $IN --frozen-prompts $FROZEN \
      --price-in 0.75 --price-out 4.5 --budget-usd 2.5 \
      --out $OUT/gpt_v4_full_20261115.json --label gpt-5.4-mini-v4
    ;;
  qwen-pretest)
    $CLI run --backend ollama --input $IN --frozen-prompts $FROZEN --only "G049#1" \
      --out $OUT/qwen_v4_pretest_20261116.json --label qwen3-8b-v4-pretest
    ;;
  qwen-full)
    $CLI run --backend ollama --input $IN --frozen-prompts $FROZEN \
      --out $OUT/qwen_v4_full_20261116.json --label qwen3-8b-v4
    ;;
  score)
    $CLI compare $OUT/gpt_v4_full_20261115.json $OUT/qwen_v4_full_20261116.json > $OUT/v4_compare_gpt_qwen_20261116.json
    $CLI judge-sheet $OUT/qwen_v4_full_20261116.json $OUT/qwen_v4_judge_20261116.csv
    ;;
  *)
    echo "usage: $0 check|gpt-pretest|gpt-full|qwen-pretest|qwen-full|score" >&2; exit 2 ;;
esac
