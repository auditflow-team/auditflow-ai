# 강의실 PC Qwen3-8B 실행 가이드 — Document Focus Simple (2026-11-16)

> SIMULATION / NOT FOR REGULATORY USE. 대상: 최윤지 (강의실 Windows PC). 외부 전송 없음 — Qwen은 로컬 Ollama만 사용합니다.
> **GPT 실험은 다시 실행하지 않습니다. 프롬프트·스키마·검증기(simple-1.1)·평가 기준을 바꾸지 않습니다.**
> 비교 조건: 계약 `b86ace6574de1d8c`, 동결 입력 `1ed65351…`, 입력 `f8adf0d0…`, 라벨 `cc06c6fa…`, 코퍼스 지문 `3757c0d7…`.

DB·Docker·PDF 파서 없이 **코퍼스 스냅샷**(`focus_corpus_snapshot_20261115.json`)으로 실행합니다. 스냅샷은 2026-11-15에
같은 190문서의 저장 청크·PDF 페이지 원문을 DB에서 읽어 만든 것이며, (1) 스냅샷으로 다시 만든 렌더링 입력이 동결 입력과 바이트 단위로 같고
(2) GPT 원출력 190건을 스냅샷으로 다시 검증한 결과가 DB 경로와 차이 0건임을 확인했습니다(Windows Python 3.12 venv에서도 0건).

## 0. PC 사양 확인 (PowerShell)

```powershell
Get-ComputerInfo | Select-Object OsName, OsVersion, CsTotalPhysicalMemory
Get-CimInstance Win32_VideoController | Select-Object Name, AdapterRAM, DriverVersion
nvidia-smi          # NVIDIA GPU면 VRAM·드라이버 확인. 없으면 CPU 실행(매우 느림)
```
권장: NVIDIA GPU VRAM 8GB 이상(qwen3:8b + `num_ctx 16384`), RAM 16GB 이상. VRAM이 부족하면 Ollama가 일부를 CPU로 내려 느려집니다
(설정을 바꾸면 비교 조건이 달라지므로 `num_ctx`·`num_predict`는 바꾸지 않습니다).

## 1. 코드 받기 (줄바꿈 설정 필수)

GPT 실행 PC는 Git for Windows 기본값 `core.autocrlf=true`(작업 파일 CRLF)였습니다. 입력·라벨 파일의 **바이트 해시**가 `compare` 조건이라
같은 설정으로 받아야 합니다.

```powershell
git --version
git clone -c core.autocrlf=true --branch exp/focus-v4 --single-branch https://github.com/auditflow-team/auditflow-ai.git auditflow-qwen
cd auditflow-qwen
git log --oneline -1          # 푸시된 커밋 SHA와 같은지 확인 (완료 보고 참고)
```

## 2. Python 가상환경

Python 3.12 권장 (GPT 실행 컨테이너 3.12.16, Windows 검증 3.12).

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install "numpy>=1.26,<3" "sqlalchemy>=2,<3" "pgvector>=0.3,<1" "pytest>=8,<9" "pymupdf>=1.24,<2"
```
- numpy·sqlalchemy·pgvector: 실험 코드가 import하는 공용 모듈의 의존성 (DB에 연결하지 않음). pymupdf: 테스트 공용 `conftest.py`용.
- PowerShell 실행 정책 때문에 `.ps1`이 막히면: `Set-ExecutionPolicy -Scope Process Bypass`

## 3. 이전 데이터 패키지 복원

USB 등으로 가져온 `auditflow_qwen_transfer_20261116.zip`을 저장소 안 `storage\rag\focus`에 풉니다 (`storage/`는 Git 제외).

```powershell
New-Item -ItemType Directory -Force storage\rag\focus | Out-Null
Expand-Archive -Path <USB경로>\auditflow_qwen_transfer_20261116.zip -DestinationPath storage\rag\focus
Get-ChildItem storage\rag\focus
```

## 4. 동결 확인

```powershell
$env:PYTHONIOENCODING = "utf-8"
.\.venv\Scripts\python.exe ai\rag_focus_eval\simple\verify_freeze.py --data storage\rag\focus     # 마지막 줄 ALL OK
Get-FileHash storage\rag\focus\* -Algorithm SHA256 | Format-Table Hash, Path -AutoSize          # 패키지 SHA256SUMS.txt와 대조
.\ai\rag_focus_eval\simple\run_simple.ps1 check                                                  # 계약 지문 + 테스트
```
`input_sha256`·`labels_sha256`가 FAIL이면 1단계 줄바꿈 설정 문제입니다 (`git config core.autocrlf true` 후 `git rm --cached -r . ; git reset --hard` 대신
**새 폴더로 다시 clone** 권장).

## 5. Ollama와 Qwen3-8B

```powershell
winget install Ollama.Ollama         # 또는 https://ollama.com/download 설치 파일
ollama --version
ollama pull qwen3:8b
ollama list                          # qwen3:8b 의 ID(manifest digest 앞부분) 기록
ollama show qwen3:8b                 # parameters·quantization·context length 기록
Invoke-RestMethod http://127.0.0.1:11434/api/tags | ConvertTo-Json -Depth 5   # details.format = gguf, remote_host 없음
```
- 실행기는 호출마다 `/api/tags`로 `qwen3:8b`가 **로컬 gguf**인지 확인하고, 결과 파일 `model`에 `qwen3:8b@sha256:<manifest digest>`를 남깁니다.
- 주소는 `http://127.0.0.1:11434` (기본). 다른 PC·클라우드 모델은 연결하지 않습니다.
- 생성 설정은 코드에 고정: temperature 0, `num_ctx 16384`, `num_predict 1500`, `think false`, 병렬 1, 타임아웃 600초.

## 6. 사전 테스트 (G049#1, 5문서)

```powershell
.\ai\rag_focus_eval\simple\run_simple.ps1 qwen-pretest
```
확인 (결과 `storage\rag\focus\qwen_simple_pretest_20261116.json`의 `metrics.usage`):
- `context_overflow == 0` (입력 잘림 없음), `output_truncated == 0`, `finish_reasons`가 모두 `stop`
- `status`에 `UNAVAILABLE`/`PROMPT_NOT_FROZEN`가 없을 것 (있으면 입력이 동결과 다름 → 중단)
- 문서당 지연(`latency_ms_per_document`)으로 전체 소요 시간 추정 (190 × p50)

```powershell
.\.venv\Scripts\python.exe -c "import json;m=json.load(open(r'storage\rag\focus\qwen_simple_pretest_20261116.json',encoding='utf-8'))['metrics'];print(m['status']['status_counts']);print(m['usage'])"
```

## 7. 전체 190문서

```powershell
.\ai\rag_focus_eval\simple\run_simple.ps1 qwen-full       # 결과: storage\rag\focus\qwen_simple_full_20261116.json
```
- 기존 결과 파일이 있으면 덮어쓰지 않고 멈춥니다(파일명 바꿔 실행).
- 중간에 멈추면 같은 파일명으로 재실행하지 말고, 멈춘 사실과 원인(메모리·타임아웃)을 기록합니다.

## 8. GPT와 같은 기준으로 비교

```powershell
.\ai\rag_focus_eval\simple\run_simple.ps1 score
#  → simple_compare_gpt_qwen_20261116.json (계약·입력·코퍼스·라벨·동결 입력이 다르면 비교 거부)
#  → qwen_simple_judge_20261116.csv (요약 표시 문서마다 1행, 판정 칸 UNREVIEWED)
```
1. 판정표를 `ai\rag_focus_eval\simple\JUDGE_RUBRIC.md` 기준으로 채웁니다(원본 PDF `backend\dummy_data\*.pdf`와 대조, GPT와 같은 기준·같은 코드 체계).
   GPT 판정은 `gpt_simple_judge_claude_20261115.csv` (Claude Code LLM 잠정 판정)입니다. 같은 판정자·같은 방식으로 판정해야 비교가 공정합니다.
2. 지표: `python -m rag_focus_eval.simple.cli_simple judge-metrics <채운 csv>` (판정 지표), `compare` 결과의 자동 지표(요약·보류·출처·지연·토큰).
3. 보고 항목: 관련 내용 정확 요약 비율 · 미요약(과보류) · 관련 없음 보류 · 사실 정확도 · 다른 대상 오귀속 · 값 종류 혼동 · 출처 정확도 · 지연·토큰
   (Qwen 비용은 0, 측정 PC 사양을 함께 기록).

## 9. 끝나면

- 새 결과 파일 SHA-256 기록: `Get-FileHash storage\rag\focus\qwen_* -Algorithm SHA256`
- 결과 파일(요약·근거 원문 포함)은 Git에 올리지 않습니다. 커밋·푸시는 별도 승인 후.

## Git Bash로 실행하려면 (선택)

`run_simple.sh`는 Linux·Git Bash용입니다(`python`이 PATH의 venv여야 함). Windows에서는 위 `run_simple.ps1`을 권장합니다.
Git Bash: `source .venv/Scripts/activate && export PYTHONPATH=ai EVIDENCE_ANSWER_LOCAL_URL=http://127.0.0.1:11434 && sh ai/rag_focus_eval/simple/run_simple.sh check`
(`.sh`의 qwen 단계는 스냅샷 옵션이 없어 DB가 필요합니다 — 강의실 PC에서는 `.ps1`을 쓰세요.)
