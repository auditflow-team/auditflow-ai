"""X7 token / cost estimate from the prepared input file. Runs in the separate experiment venv (tiktoken).

  TIKTOKEN_CACHE_DIR=... <experiment venv python> ai/rag_x7/estimate.py storage/rag/x7/pilot-inputs.json
Imports only the standard library and tiktoken (no project code, no API call).
"""

import json
import sys

import tiktoken

PRICE_PER_M = {"input": 0.15, "output": 0.60}  # last known list price; must be re-checked
OUTPUT_ESTIMATE, OUTPUT_CAP = 200, 400
CHAT_OVERHEAD = 12  # per-message framing tokens (approximation)


def main(path):
    data = json.load(open(path, encoding="utf-8"))
    enc = tiktoken.encoding_for_model("gpt-4o-mini")
    sys_tok = len(enc.encode(data["system_prompt"]))
    schema_tok = len(enc.encode(json.dumps(data["schema"], ensure_ascii=False)))
    total_in, per_q = 0, {}
    for qid, q in data["queries"].items():
        tin = sum(sys_tok + schema_tok + len(enc.encode(c["user_message"])) + 2 * CHAT_OVERHEAD for c in q["calls"])
        per_q[qid] = {"calls": len(q["calls"]), "input_tokens": tin}
        total_in += tin
    calls = sum(v["calls"] for v in per_q.values())
    cost = lambda out: round(total_in / 1e6 * PRICE_PER_M["input"] + calls * out / 1e6 * PRICE_PER_M["output"], 5)  # noqa: E731
    print(json.dumps({"encoding": enc.name, "system_tokens": sys_tok, "schema_tokens_approx": schema_tok, "per_query": per_q,
                      "calls": calls, "input_tokens": total_in,
                      "usd_expected_output": cost(OUTPUT_ESTIMATE), "usd_output_cap": cost(OUTPUT_CAP),
                      "price_basis": PRICE_PER_M}, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
