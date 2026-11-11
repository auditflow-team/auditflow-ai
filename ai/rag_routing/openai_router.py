"""G0: GPT-4o-mini 질문 라우터 (Chat Completions + Structured Outputs). SIMULATION / NOT FOR REGULATORY USE.

- 분류 지시는 Jev J0 고정 설정(``r1_dev38_j0_j1_v1.json``)의 instructions·criteria를 그대로 씁니다.
  제공자 형식 차이로 달라지는 부분은 (1) criteria를 system 메시지 안에 나열하는 것, (2) 출력 형식 안내 1문장뿐입니다.
- 출력은 JSON Schema ``{"route": enum[DOCUMENT_SEARCH, EVIDENCE_ANSWER]}`` (strict). 분류 외 답변을 만들지 않습니다.
- 재시도 없음(``max_retries=0``). 실패는 outcome으로 기록하고 정답으로 치지 않습니다.
- API 키는 Worktree 루트 .env의 OPENAI_API_KEY에서만 읽고 출력·기록하지 않습니다.
"""

from __future__ import annotations

import json
from pathlib import Path
import time

from rag_routing import route_one as R
from rag_routing.dataset import RouteItem

API_KEY_NAME = "OPENAI_API_KEY"
OUTPUT_NOTE = "답변은 질문에 답하지 말고, 위 두 값 중 하나를 route 값으로만 출력합니다."
SCHEMA = {"type": "json_schema", "json_schema": {
    "name": "route_decision", "strict": True,
    "schema": {"type": "object", "additionalProperties": False, "required": ["route"],
               "properties": {"route": {"type": "string", "enum": list(R.LABELS)}}}}}


def load_api_key(env_file: Path = R.ENV_FILE) -> str | None:
    from dotenv import dotenv_values
    if not Path(env_file).is_file():
        return None
    value = (dotenv_values(env_file).get(API_KEY_NAME) or "").strip()
    return value or None


def system_prompt(instructions: str, criteria: dict) -> str:
    lines = [instructions, "", "선택지:"] + [f"- {k}: {criteria[k]}" for k in R.LABELS] + ["", OUTPUT_NOTE]
    return "\n".join(lines)


def request_params(g0: dict, query: str) -> dict:
    return {"model": g0["model"], "temperature": g0["temperature"], "max_tokens": g0["max_tokens"],
            "response_format": SCHEMA,
            "messages": [{"role": "system", "content": g0["system_prompt"]}, {"role": "user", "content": query}]}


def cost_usd(prompt_tokens, completion_tokens, price: dict):
    if prompt_tokens is None or completion_tokens is None:
        return None
    return round(prompt_tokens * price["input_per_mtok"] / 1e6 + completion_tokens * price["output_per_mtok"] / 1e6, 8)


def classify(client, g0: dict, item: RouteItem, call_order: int, experiment: str = "G0") -> dict:
    """1회 호출 → evaluate.summarize와 같은 모양의 기록 + OpenAI 전용 필드(cost_usd, system_fingerprint)."""
    import openai
    rec = {"experiment": experiment, "query_id": item.query_id, "source_dataset": item.source_dataset,
           "expected": item.route, "predicted": None, "outcome": None, "confidence": None, "probabilities": None,
           "latency_ms": None, "model_response": None, "input_tokens": None, "output_tokens": None,
           "cached_input_tokens": None, "cost_usd": None, "system_fingerprint": None, "finish_reason": None,
           "call_order": call_order, "error": None}
    t0 = time.perf_counter()
    try:
        resp = client.chat.completions.create(**request_params(g0, item.query))
    except openai.APITimeoutError as exc:
        return _fail(rec, t0, "TIMEOUT", exc, None)
    except openai.APIConnectionError as exc:
        return _fail(rec, t0, "CONNECTION_ERROR", exc, None)
    except openai.APIStatusError as exc:
        return _fail(rec, t0, "API_ERROR", exc, exc.status_code)
    except openai.OpenAIError as exc:
        return _fail(rec, t0, "PARSE_ERROR", exc, None)
    rec["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    usage = resp.usage
    details = getattr(usage, "prompt_tokens_details", None) if usage else None
    rec.update(model_response=resp.model, system_fingerprint=resp.system_fingerprint,
               input_tokens=usage.prompt_tokens if usage else None,
               output_tokens=usage.completion_tokens if usage else None,
               cached_input_tokens=getattr(details, "cached_tokens", None) if details else None)
    rec["cost_usd"] = cost_usd(rec["input_tokens"], rec["output_tokens"], g0["price"])
    choice = resp.choices[0] if resp.choices else None
    if choice is None:
        return _parse_fail(rec, "NoChoice", "response has no choices")
    rec["finish_reason"] = choice.finish_reason
    if getattr(choice.message, "refusal", None):
        return _parse_fail(rec, "Refusal", str(choice.message.refusal)[:200])
    try:
        route = json.loads(choice.message.content or "")["route"]
    except (ValueError, KeyError, TypeError) as exc:
        return _parse_fail(rec, "InvalidJSON", f"{type(exc).__name__}: {str(choice.message.content)[:120]}")
    if route not in R.LABELS:
        return _parse_fail(rec, "UnexpectedLabel", f"label {route!r} outside {R.LABELS}")
    rec["predicted"] = route
    rec["outcome"] = "CORRECT" if route == item.route else ("FALSE_EVIDENCE" if item.route == R.LABELS[0]
                                                           else "MISSED_EVIDENCE")
    return rec


def _fail(rec, t0, kind, exc, status):
    rec["latency_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    rec.update(outcome=kind, error={"type": type(exc).__name__, "status": status, "message": str(exc)[:300]})
    return rec


def _parse_fail(rec, etype, message):
    rec.update(predicted=None, outcome="PARSE_ERROR", error={"type": etype, "status": None, "message": message})
    return rec


def make_client(api_key: str, g0: dict, http_client=None):
    from openai import OpenAI
    return OpenAI(api_key=api_key, max_retries=g0["max_retries"], timeout=g0["timeout_s"], http_client=http_client)


def run_all(items, g0: dict, client) -> list[dict]:
    return [classify(client, g0, item, n) for n, item in enumerate(items, start=1)]
