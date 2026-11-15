#!/bin/sh
# Document Focus Simple 실행 명령 (실험 전용). SIMULATION / NOT FOR REGULATORY USE. 저장소 루트에서, PYTHONPATH에 ai·backend.
# 단계: check | gpt-pretest | gpt-full | qwen-pretest | qwen-full | score
# GPT 단계는 외부 전송 예외 6회차 팀 동의 후에만. 승인 스위치는 이 프로세스에만.
set -eu
IN=ai/rag_focus_eval/data/focus_eval_input_v1.json
FROZEN=storage/rag/focus/simple_frozen_prompts_20261115.jsonl
OUT=storage/rag/focus
CLI="python -m rag_focus_eval.simple.cli_simple"
PRETEST="G054#1,G088#2,G104#1"
case "${1:-}" in
  check)
    python ai/rag_focus_eval/simple/verify_freeze.py --data storage/rag/focus
    echo "1ed65351de58fe0e75162761b093a552d2eca612c135c9b8602cf1ed8b620817  $FROZEN" | sha256sum -c
    $CLI contract | grep '"contract"' ;;
  gpt-pretest)
    EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER=approved $CLI run --backend openai --input $IN --frozen-prompts $FROZEN --only "$PRETEST" \
      --price-in 0.75 --price-out 4.5 --budget-usd 0.3 --out $OUT/gpt_simple_pretest_20261115.json --label gpt-5.4-mini-simple-pretest ;;
  gpt-full)
    EVIDENCE_FOCUS_EXTERNAL_DOC_TRANSFER=approved $CLI run --backend openai --input $IN --frozen-prompts $FROZEN \
      --price-in 0.75 --price-out 4.5 --budget-usd 2.0 --chars-per-token 1.5 --out $OUT/gpt_simple_full_20261115.json --label gpt-5.4-mini-simple ;;
  qwen-pretest)
    $CLI run --backend ollama --input $IN --frozen-prompts $FROZEN --only "G049#1" --out $OUT/qwen_simple_pretest_20261116.json --label qwen3-8b-simple-pretest ;;
  qwen-full)
    $CLI run --backend ollama --input $IN --frozen-prompts $FROZEN --out $OUT/qwen_simple_full_20261116.json --label qwen3-8b-simple ;;
  score)
    $CLI compare $OUT/gpt_simple_full_20261115.json $OUT/qwen_simple_full_20261116.json > $OUT/simple_compare_gpt_qwen_20261116.json
    $CLI judge-sheet $OUT/qwen_simple_full_20261116.json $OUT/qwen_simple_judge_20261116.csv ;;
  *) echo "usage: $0 check|gpt-pretest|gpt-full|qwen-pretest|qwen-full|score" >&2; exit 2 ;;
esac
