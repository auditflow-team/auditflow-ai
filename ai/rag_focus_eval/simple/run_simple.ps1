# Document Focus Simple — Windows PowerShell 실행 (실험 전용). SIMULATION / NOT FOR REGULATORY USE.
# 사용: 저장소 루트에서  .\ai\rag_focus_eval\simple\run_simple.ps1 <단계>   (단계: check | qwen-pretest | qwen-full | score)
# 전제: .venv 가상환경, 이전 패키지를 $env:FOCUS_DATA 폴더에 풀어 둠, Ollama qwen3:8b 실행 중. 외부 전송 없음.
param([Parameter(Mandatory = $true)][ValidateSet("check", "qwen-pretest", "qwen-full", "score")][string]$Step)
$ErrorActionPreference = "Stop"
$Repo = (Resolve-Path "$PSScriptRoot\..\..\..").Path
$Data = if ($env:FOCUS_DATA) { $env:FOCUS_DATA } else { "$Repo\storage\rag\focus" }
$Py = if ($env:FOCUS_PY) { $env:FOCUS_PY } else { "$Repo\.venv\Scripts\python.exe" }
$env:PYTHONPATH = "$Repo\ai"; $env:PYTHONIOENCODING = "utf-8"
if (-not $env:EVIDENCE_ANSWER_LOCAL_URL) { $env:EVIDENCE_ANSWER_LOCAL_URL = "http://127.0.0.1:11434" }
$In = "$Repo\ai\rag_focus_eval\data\focus_eval_input_v1.json"
$Frozen = "$Data\simple_frozen_prompts_20261115.jsonl"
$Snap = "$Data\focus_corpus_snapshot_20261115.json"
$Cli = @("-m", "rag_focus_eval.simple.cli_simple")
Set-Location $Repo
switch ($Step) {
  "check" {
    & $Py $Cli contract
    & $Py -m pytest -q -p no:cacheprovider ai\tests\test_focus_simple.py ai\tests\test_focus_v4.py ai\tests\test_abc_candidate.py
  }
  "qwen-pretest" {
    & $Py $Cli run --backend ollama --input $In --frozen-prompts $Frozen --snapshot $Snap --only "G049#1" `
      --out "$Data\qwen_simple_pretest_20261116.json" --label qwen3-8b-simple-pretest
  }
  "qwen-full" {
    & $Py $Cli run --backend ollama --input $In --frozen-prompts $Frozen --snapshot $Snap `
      --out "$Data\qwen_simple_full_20261116.json" --label qwen3-8b-simple
  }
  "score" {
    & $Py $Cli compare "$Data\gpt_simple_full_20261115.json" "$Data\qwen_simple_full_20261116.json" |
      Out-File -Encoding utf8 "$Data\simple_compare_gpt_qwen_20261116.json"
    & $Py $Cli judge-sheet "$Data\qwen_simple_full_20261116.json" "$Data\qwen_simple_judge_20261116.csv"
  }
}
