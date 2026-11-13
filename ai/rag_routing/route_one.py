r"""R1: Jev(TypeSafe AI)로 질문 1개를 DOCUMENT_SEARCH / EVIDENCE_ANSWER로 분류하는 단일 호출 스크립트.

SIMULATION / NOT FOR REGULATORY USE. 연구·평가 실험이며 운영 RAG, QA, Context Checker, Release Gate에 연결하지 않습니다.

  # 계획만 출력 (네트워크 호출 없음, 기본값)
  .\.venv\Scripts\python.exe -m rag_routing.route_one
  # 실제 API 1회 호출 (사용자 승인 후에만)
  .\.venv\Scripts\python.exe -m rag_routing.route_one --call-api

- API 키는 Worktree 루트의 .env(TYPESAFE_API_KEY)에서만 읽습니다. 셸 환경변수는 쓰지 않으며, 키는 출력·기록하지 않습니다.
- 자동 재시도 없음: RetryPolicy(max_retries=0, 연결·타임아웃 오류도 재시도 안 함). SDK 기본값은 2회 재시도입니다.
- 비용: SDK 응답에 비용 필드가 없어 기록하지 않습니다(null). 토큰 수는 API가 보고할 때만 기록합니다.
"""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / ".env"
OUT_DIR = ROOT / "storage" / "rag" / "query-routing"
API_KEY_NAME = "TYPESAFE_API_KEY"
BASE_URL = "https://api.typesafe.ai"
MODEL = "jev-latest"  # SDK 기본 별칭. 실제 해석된 모델은 응답의 model로 기록
TIMEOUT_S = 30.0
QUESTION_NAME = "route"
LABELS = ("DOCUMENT_SEARCH", "EVIDENCE_ANSWER")
INSTRUCTIONS = "감사 대응 시스템에 들어온 사용자 질문입니다. 이 질문을 처리할 경로를 하나 고르세요."
CRITERIA = {
    "DOCUMENT_SEARCH": "관련 문서나 보고서 자체를 찾아 달라는 질문 (예: 어떤 문서가 있는지, 해당 보고서를 보여 달라)",
    "EVIDENCE_ANSWER": "문서 내부의 구체적 내용, 수치, 조건, 원인 등을 묻는 질문",
}
DEFAULT_QUERY = "ABC 제품의 변경관리 보고서에서 변경 사유가 무엇인가요?"
DEFAULT_EXPECTED = "EVIDENCE_ANSWER"
MARKER = "SIMULATION / NOT FOR REGULATORY USE"


def load_api_key(env_file: Path = ENV_FILE) -> str | None:
    """지정한 .env 파일만 읽습니다(os.environ을 바꾸지 않음). 없거나 비어 있으면 None."""
    from dotenv import dotenv_values
    if not env_file.is_file():
        return None
    value = (dotenv_values(env_file).get(API_KEY_NAME) or "").strip()
    return value or None


def build_questions() -> dict:
    from typesafe_sdk import Choice
    return {QUESTION_NAME: Choice(instructions=INSTRUCTIONS, criteria=dict(CRITERIA))}


def no_retry():
    from typesafe_sdk import RetryPolicy
    return RetryPolicy(max_retries=0, api_connection_error=False, api_timeout_error=False)


def sdk_version() -> str:
    from importlib.metadata import version
    return version("typesafe-sdk")


def base_record(query: str, expected: str, model: str) -> dict:
    return {"marker": MARKER, "experiment": "R1 query routing (single call)",
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "query": query, "expected": expected, "labels": list(LABELS),
            "model_requested": model, "model_response": None, "sdk": "typesafe-sdk", "sdk_version": sdk_version(),
            "base_url": BASE_URL, "retry": "disabled (max_retries=0)", "timeout_s": TIMEOUT_S,
            "label": None, "correct": None, "confidence": None, "probabilities": None, "latency_ms": None,
            "usage": None, "cost": None, "cost_note": "SDK 0.7.5 응답에 비용 필드 없음", "error": None}


def run_once(query: str, expected: str, *, api_key: str, model: str = MODEL, transport=None) -> dict:
    """API를 정확히 1회 호출하고 결과를 기록용 dict로 돌려줍니다. 오류도 dict에 담아 돌려줍니다(재시도 없음)."""
    from typesafe_sdk import TypeSafeClient, TypeSafeError
    rec = base_record(query, expected, model)
    t0 = time.perf_counter()
    try:
        with TypeSafeClient(api_key=api_key, model=model, base_url=BASE_URL, timeout=TIMEOUT_S, retry=no_retry(),
                            transport=transport) as client:
            resp = client.system_one(query, build_questions())
        rec["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        ans = resp.answers[QUESTION_NAME]
        rec.update(model_response=resp.model, label=ans.choice, correct=ans.choice == expected,
                   confidence=ans.confidence, probabilities=dict(ans.probabilities),
                   usage={"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens})
        if ans.choice not in LABELS:
            rec["error"] = {"type": "UnexpectedLabel", "message": f"label outside {LABELS}"}
    except TypeSafeError as exc:
        rec["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        rec["error"] = {"type": type(exc).__name__, "status": getattr(exc, "status", None), "message": str(exc)[:500]}
    if api_key and api_key in json.dumps(rec, ensure_ascii=False):
        raise RuntimeError("API key leaked into the record; refusing to return it")
    return rec


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="R1 Jev single-question routing call")
    p.add_argument("--query", default=DEFAULT_QUERY)
    p.add_argument("--expected", default=DEFAULT_EXPECTED, choices=LABELS)
    p.add_argument("--model", default=MODEL)
    p.add_argument("--env-file", type=Path, default=ENV_FILE)
    p.add_argument("--out", type=Path, default=OUT_DIR)
    p.add_argument("--call-api", action="store_true", help="실제 API를 1회 호출합니다. 없으면 계획만 출력합니다.")
    args = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # Windows 콘솔(cp949)에서 한글 질문이 깨지지 않도록
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    if not args.call_api:
        plan = base_record(args.query, args.expected, args.model)
        plan.update(dry_run=True, env_file=str(args.env_file), api_key_present=load_api_key(args.env_file) is not None,
                    criteria=CRITERIA, instructions=INSTRUCTIONS)
        print(json.dumps(plan, ensure_ascii=False, indent=1))
        return 0

    api_key = load_api_key(args.env_file)
    if api_key is None:
        print(f"STOP: {API_KEY_NAME} not found in {args.env_file}", file=sys.stderr)
        return 2
    rec = run_once(args.query, args.expected, api_key=api_key, model=args.model)
    args.out.mkdir(parents=True, exist_ok=True)
    out = args.out / f"route-one-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
    out.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(rec, ensure_ascii=False, indent=1))
    print(f"saved: {out}", file=sys.stderr)
    return 1 if rec["error"] else 0


if __name__ == "__main__":
    sys.exit(main())
