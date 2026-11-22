"""STEP 3-C: one-time recovery run of the secondary extraction (G061 retry + G062..G110 first run).

SIMULATION / NOT FOR REGULATORY USE

Authority: prereg §7 infra-error rerun with identical settings (Yerim approval, addendum record by Yerim).
This wrapper does NOT change extraction, Scope correction, request_text, gates, prompt or model.
It reuses `rag_gold_v2.final_candidates` unchanged (validate_execution, SnapshotLLM, freeze_inputs,
write_once) and only adds provenance: run ID, per-question execution ID, link to the failed first run.

- Previous run output is read-only and hash-checked; nothing is overwritten (exclusive creation).
- One call per question, SDK max_retries=0, no manual retry. A systemic API error stops the run and
  later questions are NOT_EXECUTED (same rule as A9).
- Only OPENAI_API_KEY is read from the given env file; its value is never printed or written.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import urllib.request
import uuid

from rag_gold_v2 import final_candidates as fc

ROOT = fc.ROOT
BASE = ROOT / "reports/rag/final-candidates"
PREV_OUT = BASE / "secondary/action-item-inputs.json"
PREV_SHA = "3c101f27100a4331eb8d868465858e30be9fd0fe2bf94b7e846fff73fd12c819"
PREV_EVENTS = BASE / "secondary/action-item-inputs.events.jsonl"
PREV_STARTED = BASE / "secondary/action-item-inputs.started.json"
PRIMARY_SHA = "05d50c882b69ab32e59197c064897bedb269ec04f48cdc8e7c8b867b90fb7f58"
RAW_SHA = "8d10f0a9e41fefa2c2718833f920aa535fafe7efaae34ed19408c47668b00926"
MODEL = "gpt-5.4-mini"
PROMPT = "action-item-extraction/v2.1.1"
METHOD = "request-text/v2.1-original-span-ids"
RETRY_ID = "G061"


def rel(path: Path) -> str:
    return str(path.resolve().relative_to(ROOT)).replace("\\", "/")


def load_key(env_file: Path) -> None:
    for line in env_file.read_text(encoding="utf-8-sig").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            if k.strip() == "OPENAI_API_KEY":
                os.environ["OPENAI_API_KEY"] = v.strip().strip('"').strip("'")
    if not os.environ.get("OPENAI_API_KEY"):
        raise fc.GateError("OPENAI_API_KEY missing")


def check_network_env() -> dict:
    proxies = sorted(k for k in os.environ if "proxy" in k.lower())
    system = urllib.request.getproxies()  # env + Windows registry, as used by httpx trust_env
    if proxies or system:
        raise fc.GateError(f"Proxy configuration present: env={proxies} system={sorted(system)}")
    return {"proxy_env_vars": [], "system_proxies": {}, "custom_base_url": False}


def prior_run() -> dict:
    data = PREV_OUT.read_bytes()
    if fc.sha(data) != PREV_SHA:
        raise fc.GateError("Previous run output hash changed")
    prev = json.loads(data)
    by_id = {q["question_id"]: q for q in prev["questions"]}
    return {"prev": prev, "by_id": by_id, "record": {
        "output": rel(PREV_OUT), "output_sha256": PREV_SHA,
        "events": rel(PREV_EVENTS), "events_sha256": fc.sha(PREV_EVENTS.read_bytes()),
        "started": rel(PREV_STARTED), "started_sha256": fc.sha(PREV_STARTED.read_bytes()),
        "runtime_commit": prev.get("runtime_commit"), "started_at": prev.get("started_at"),
        "stop_reason": prev.get("stop_reason"), "summary": prev.get("summary")}}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ("config", "readiness", "raw-source", "out", "env-file"):
        p.add_argument("--" + flag, type=Path, required=True)
    p.add_argument("--config-sha256", required=True)
    args = p.parse_args(argv)
    args.command = "extract"

    load_key(args.env_file)
    network = check_network_env()
    provenance = fc.validate_execution(args)  # tracing off, frozen code/config, clean tree, readiness@HEAD
    if args.out.exists() or args.out.resolve() == PREV_OUT.resolve():
        raise fc.GateError("Output already exists / would overwrite previous run")
    if fc.sha((BASE / "primary/primary-candidates.json").read_bytes()) != PRIMARY_SHA:
        raise fc.GateError("Primary candidates changed")
    raw_bytes = args.raw_source.read_bytes()
    if fc.sha(raw_bytes) != RAW_SHA:
        raise fc.GateError("Raw source hash mismatch")
    source = json.loads(raw_bytes)
    fc.validate_raw_source(source)
    readiness = json.loads(args.readiness.read_bytes())
    if readiness.get("raw_source_contract_verified") is not True or readiness.get("raw_source_sha256") != RAW_SHA:
        raise fc.GateError("Readiness does not bind the raw source")
    prior = prior_run()
    from app.action_items.extraction import PROMPT_VERSION
    from app.action_items.request_text import METHOD_VERSION
    if (PROMPT_VERSION, METHOD_VERSION) != (PROMPT, METHOD):
        raise fc.GateError("Prompt/METHOD_VERSION differs")

    llm = fc.SnapshotLLM()
    client = llm.delegate._client
    if llm.model != MODEL or client.max_retries != 0:
        raise fc.GateError("Model or retry setting differs")
    # Same client/process as generation: GET only, no generation, no Gold text.
    got = client.models.retrieve(MODEL)
    network.update(model_get={"method": f"GET /v1/models/{MODEL}", "returned_id": got.id,
                              "status": "PASS", "generation_calls": 0, "checked_at": fc.utc(),
                              "same_process_and_client_as_generation": True},
                   sdk_max_retries=client.max_retries)

    run_id = str(uuid.uuid4())
    started = {**provenance, "started_at": fc.utc(), "track": "extract-recovery", "run_id": run_id,
               "raw_source_sha256": RAW_SHA, "auditor_id": fc.FIXED_AUDITOR_ID,
               "audit_session_id": fc.FIXED_SESSION_ID, "previous_run": prior["record"],
               "runner": rel(Path(__file__)), "runner_sha256": fc.sha(Path(__file__).read_bytes()),
               "network": network}
    fc.write_once(args.out.with_suffix(".started.json"), started)

    def annotate(q):
        old = prior["by_id"][q["question_id"]]
        q["run_id"] = run_id
        q["execution_id"] = str(uuid.uuid5(uuid.UUID(run_id), q["question_id"]))
        q["previous_run_status"] = old["status"]
        if q["question_id"] == RETRY_ID:
            q["is_retry"] = True
            q["retry"] = {"attempt_number_overall": 2, "attempts_in_this_run": q["model_call_count"],
                          "previous_attempt_error_type": old.get("api_error_type"),
                          "previous_attempt_outcome": old["outcome"],
                          "previous_attempt_response_received": bool(old["model_responses"]),
                          "previous_run_output_sha256": PREV_SHA,
                          "authority": "prereg §7 infra-error rerun; Yerim approval",
                          "no_further_retry": True}
        else:
            q["is_retry"] = False
            q["first_execution_in_this_run"] = q["execution_attempted"]

    with args.out.with_suffix(".events.jsonl").open("x", encoding="utf-8", newline="\n") as journal:
        def record(question, items):
            annotate(question)
            journal.write(fc.canonical({"question": question, "action_items": items}).decode() + "\n")
            journal.flush()
            os.fsync(journal.fileno())
            print(f"{question['question_id']} {question['outcome']}", flush=True)
        output = fc.freeze_inputs(source, llm, on_question=record)

    snapshots = sorted({r.get("model") for r in output["model_responses"] if r.get("model")})
    output.update(provenance, raw_source_file_sha256=RAW_SHA, schema_version="final-action-inputs-v2-recovery",
                  run_id=run_id, track="extract-recovery", requested_model=MODEL,
                  observed_model_snapshots=snapshots,
                  previous_run=prior["record"],
                  recovery={"authority": "prereg §7 (infra error -> same-settings rerun); Yerim approval",
                            "addendum_record": "Yerim (A8 per request; local A8/A9 numbers already used) - PENDING",
                            "scope": {"retry": [RETRY_ID], "first_run": [f"G{i:03d}" for i in range(62, 111)]},
                            "max_calls_per_question": 1, "sdk_auto_retry": False,
                            "previous_g061_snapshot_inferred": False},
                  environment_changes={
                      "previous": "Codex sandbox; APIConnectionError on first POST (proxy 127.0.0.1:9 reported in Codex session)",
                      "current": "Claude Code on same Windows host; no proxy env/system proxy; direct network",
                      "interpreter": "same: .worktrees/rag-work/.venv (Python 3.12)",
                      "key_source": "same: .worktrees/rag-work/.env (OPENAI_API_KEY only)",
                      "unchanged": ["code_commit", "data_commit", "model", "prompt_version", "METHOD_VERSION",
                                    "raw source", "fixed auditor/session", "frozen config"],
                      "network": network},
                  runner=rel(Path(__file__)), runner_sha256=fc.sha(Path(__file__).read_bytes()))
    fc.write_once(args.out, output)
    print(fc.sha(args.out.read_bytes()))


if __name__ == "__main__":
    try:
        main()
    except fc.GateError as exc:
        raise SystemExit(f"BLOCKED: {exc}") from None
    except Exception as exc:
        raise SystemExit(f"FAILED: {type(exc).__name__}; no retry or output replacement performed") from None
