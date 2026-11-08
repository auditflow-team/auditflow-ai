"""X6 STEP 1 — LLM Document Understanding PoC (DOC-001, DOC-024 only). Separate experiment; nothing imports it.

  PYTHONPATH=ai;backend python -m rag_x6 prepare  --env-file .env.rag-local      # no API call; freezes inputs
  PYTHONPATH=ai;backend python -m rag_x6 selftest                              # verifier on synthetic input
  PYTHONPATH=ai;backend python -m rag_x6 run      --env-file .env.rag-local --freeze-sha256 <hex>  # needs OPENAI_API_KEY

ADR-004 (검토 중): LLM use is limited to Action Item extraction and contextual context generation for indexing.
This PoC is treated as a document-level precursor of indexing context; it makes no approval / eligibility /
QA decision. Any other use (LLM reranking, evidence judgement shown to users) needs an ADR-004 update first.
Reuses: pdf_parser.PdfPageService (PyMuPDF pages), chunker.document.load / SourceDocument.index_text
(boilerplate header/footer removal), OpenAI Structured Outputs call pattern of app.action_items.openai_client
(re-stated here only to read token usage, which that client does not return). No Gold data is read.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "ai"), str(ROOT / "backend")]

from rag_x6.prompt import PROMPT_VERSION, SYSTEM_PROMPT, build_user_message  # noqa: E402
from rag_x6.schema import SCHEMA_VERSION, DocumentIdentity, LlmProfile  # noqa: E402
from rag_x6.verify import verify_profile  # noqa: E402

TARGETS = ("DOC-001", "DOC-024")
MODEL = "gpt-4o-mini"
MAX_COMPLETION_TOKENS = 4000
# Public list price as last known (USD per 1M tokens). Must be re-checked against the current OpenAI price page.
PRICE_PER_M = {"input": 0.15, "output": 0.60}
OUT = Path("storage/rag/x6")


ROOT_ENV = ROOT / ".env"  # git-ignored; holds OPENAI_API_KEY
SECRET_PATTERN = re.compile(r"(sk-[A-Za-z0-9_\-]{6,}|Bearer\s+[A-Za-z0-9_\-.]{6,})")


def sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def load_env_without_override(path: Path) -> list[str]:
    """Load ``path`` with the existing ``rag_step1`` loader, but keep every variable that was already set
    (shell or an earlier env file wins). Returns the NAMES of variables whose file value was not applied."""
    from rag_step1.__main__ import load_environment
    if not path.exists():
        return []
    before = dict(os.environ)
    load_environment(path)
    kept = [k for k, v in before.items() if os.environ.get(k) != v]
    for k in kept:
        os.environ[k] = before[k]
    return sorted(kept)


def redact(message: str, limit: int = 200) -> str:
    """Mask API keys / bearer tokens (the loaded key value and key-shaped strings) before truncating."""
    key = os.environ.get("OPENAI_API_KEY")
    if key:
        message = message.replace(key, "***")
    return SECRET_PATTERN.sub("***", message)[:limit]


def load_document(doc_key: str):
    """Identity from the experiment DB (read-only) + boilerplate-stripped page texts from the repository PDF."""
    from sqlalchemy import create_engine, text
    from chunker.document import load
    from pdf_parser import InMemoryPageStore, PdfPageService
    engine = create_engine(os.environ["RAG_STRUCTURE_DATABASE_URL"],
                           connect_args={"options": "-c default_transaction_read_only=on"})
    with engine.connect() as c:
        row = c.execute(text("SELECT id, doc_key, document_number, title, document_type, version, sha256, file_name "
                             "FROM public.documents WHERE doc_key = :k"), {"k": doc_key}).mappings().one()
    engine.dispose()
    path = ROOT / "backend" / "dummy_data" / row["file_name"]
    service = PdfPageService(InMemoryPageStore())
    parsed = service.parse_document(path, row["id"], row["version"])
    if parsed.document.sha256 != row["sha256"]:
        raise ValueError(f"{doc_key}: PDF hash differs from documents.sha256")
    raw_pages = service.get_document_pages(parsed.document)
    src = load(raw_pages)
    pages = []
    for i, p in enumerate(raw_pages):
        start = src.page_starts[i]
        end = src.page_starts[i + 1] if i + 1 < len(src.page_starts) else len(src.text)
        pages.append((p.page, src.index_text(start, end)))
    identity = DocumentIdentity(document_id=str(row["id"]), doc_key=row["doc_key"],
                                document_number=row["document_number"], document_title=row["title"],
                                document_type=row["document_type"], version=row["version"],
                                source_sha256=row["sha256"], page_count=len(pages))
    return identity, pages, {p.page: p.text for p in raw_pages}, raw_pages[0].parser_version


def schema_sha() -> str:
    return sha(json.dumps(LlmProfile.model_json_schema(), sort_keys=True, ensure_ascii=False))


def cmd_prepare(args):
    from rag_step1.__main__ import load_environment
    load_environment(args.env_file)
    docs = {}
    for key in TARGETS:
        identity, pages, raw, parser_version = load_document(key)
        user = build_user_message(identity.model_dump(), pages)
        chars = len(SYSTEM_PROMPT) + len(user)
        removed = sum(len(raw[n]) - len(t) for n, t in pages)
        # No tokenizer library is installed (none added). Korean-heavy text: estimate 1 token per character as an
        # upper bound and 0.6 as a lower bound; the real count comes from the API usage field.
        docs[key] = {"identity": identity.model_dump(), "parser_version": parser_version,
                     "pages": len(pages), "page_text_sha256": [sha(t) for _, t in pages],
                     "user_message_sha256": sha(user), "input_chars": chars, "boilerplate_chars_removed": removed,
                     "page_chars": [len(t) for _, t in pages],
                     "est_input_tokens": {"low": int(chars * 0.6), "high": chars},
                     "schema_chars": len(json.dumps(LlmProfile.model_json_schema(), ensure_ascii=False))}
    est_in = sum(d["est_input_tokens"]["high"] + d["schema_chars"] for d in docs.values())
    est_out = MAX_COMPLETION_TOKENS * len(TARGETS)
    freeze = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "model": MODEL,
              "temperature": 0, "max_completion_tokens": MAX_COMPLETION_TOKENS, "retries_max": 1,
              "prompt_version": PROMPT_VERSION, "system_prompt_sha256": sha(SYSTEM_PROMPT),
              "schema_version": SCHEMA_VERSION, "schema_sha256": schema_sha(), "targets": list(TARGETS),
              "gold_used": False, "holdout_used": False, "documents": docs,
              "cost_estimate_usd_upper": {"input_tokens": est_in, "output_tokens_cap": est_out,
                                          "usd": round(est_in / 1e6 * PRICE_PER_M["input"] + est_out / 1e6 * PRICE_PER_M["output"], 5),
                                          "price_basis": PRICE_PER_M, "note": "list price must be re-checked"}}
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "freeze.json"
    path.write_text(json.dumps(freeze, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    Path(str(path) + ".sha256").write_text(f"{digest}  freeze.json\n", encoding="utf-8")
    print(json.dumps({"freeze_sha256": digest, **{k: v for k, v in freeze.items() if k != "documents"},
                      "documents": {k: {x: v[x] for x in ("pages", "page_chars", "input_chars", "boilerplate_chars_removed",
                                                         "est_input_tokens")} | {"identity": v["identity"]}
                                    for k, v in docs.items()}}, ensure_ascii=False, indent=1))


def cmd_selftest(args):
    """Verifier sanity check on SYNTHETIC input (no LLM): each failure mode must be caught."""
    pages = {1: "1. 목적\n본 절차는 원자재 변경의\n관리 방법을 정한다.", 2: "교육 대상자는 SOP-QA-021을 이수하였다.\n"
             "본 기록은 Validation 결과를 대체하지 않는다."}
    ev = lambda p, q, t: {"page_number": p, "exact_quote": q, "evidence_type": t}  # noqa: E731
    claim = lambda s, st, evs: {"statement": s, "status": st, "evidence": evs}  # noqa: E731
    profile = {
        "primary_purpose": claim("절차 정의", "SUPPORTED", [ev(1, "본 절차는 원자재 변경의 관리 방법을 정한다.", "DIRECT")]),
        "primary_evidence_role": claim("없는 인용", "SUPPORTED", [ev(1, "변경을 승인하였다", "DIRECT")]),
        "directly_supported_facts": [claim("교육 이수", "SUPPORTED", [ev(2, "교육 대상자는 SOP-QA-021을 이수하였다.", "DIRECT")]),
                                     claim("잘못된 페이지", "SUPPORTED", [ev(9, "교육 대상자는", "DIRECT")]),
                                     claim("참조를 직접으로", "SUPPORTED", [ev(2, "Validation 결과", "REFERENCE")]),
                                     claim("UNKNOWN을 사실로", "UNKNOWN", [])],
        "referenced_topics": [claim("Validation 언급", "SUPPORTED", [ev(2, "Validation 결과를", "DIRECT")])],
        "explicit_limitations": [claim("한계", "SUPPORTED", [ev(2, "본 기록은 Validation 결과를 대체하지 않는다.", "LIMITATION")])],
        "unknowns": ["승인일은?"]}
    LlmProfile.model_validate(profile)
    r = verify_profile(profile, pages)
    expected = ["VERIFIED_QUOTE", "INVALID", "VERIFIED_QUOTE", "INVALID", "INVALID", "INVALID", "CHECK", "VERIFIED_QUOTE"]
    got = [x["verdict"] for x in r["rows"]]
    print(json.dumps({"synthetic": True, "expected": expected, "got": got, "pass": got == expected,
                      "rows": [(x["section"], x["statement"], x["verdict"], x["issues"]) for x in r["rows"]]},
                     ensure_ascii=False, indent=1))
    env_ok, mask_ok = _selftest_env_and_redaction()
    print(json.dumps({"env_no_override": env_ok, "redaction": mask_ok}))
    if got != expected or not (env_ok and mask_ok):
        raise SystemExit(1)


def _selftest_env_and_redaction() -> tuple[bool, bool]:
    """Synthetic values only (no real key is read). Restores os.environ afterwards."""
    saved = dict(os.environ)
    tmp = OUT / "selftest-env"
    try:
        tmp.mkdir(parents=True, exist_ok=True)
        f = tmp / "test.env"
        f.write_text("X6_SELFTEST_SHARED = from-file\nX6_SELFTEST_NEW = new-value\n", encoding="utf-8")
        os.environ["X6_SELFTEST_SHARED"] = "already-set"
        os.environ.pop("X6_SELFTEST_NEW", None)
        kept = load_env_without_override(f)
        env_ok = (kept == ["X6_SELFTEST_SHARED"] and os.environ["X6_SELFTEST_SHARED"] == "already-set"
                  and os.environ["X6_SELFTEST_NEW"] == "new-value" and load_env_without_override(tmp / "missing.env") == [])
        fake = "sk-proj-" + "A1b2C3d4" * 6
        os.environ["OPENAI_API_KEY"] = fake
        masked = redact(f"AuthenticationError: Incorrect API key provided: {fake}. Header Bearer {fake}")
        mask_ok = fake not in masked and "sk-proj-A1b2" not in masked and "***" in masked
        return env_ok, mask_ok
    finally:
        os.environ.clear()
        os.environ.update(saved)
        for p in tmp.glob("*"):
            p.unlink()
        tmp.rmdir()


def cmd_run(args):
    from rag_step1.__main__ import load_environment
    load_environment(args.env_file)
    not_overridden = load_env_without_override(ROOT_ENV)  # names only; values are never printed
    if not_overridden:
        print(json.dumps({"root_env_values_not_applied (already set)": not_overridden}))
    path = OUT / "freeze.json"
    if hashlib.sha256(path.read_bytes()).hexdigest() != args.freeze_sha256:
        raise ValueError("freeze.json hash mismatch")
    freeze = json.loads(path.read_text(encoding="utf-8"))
    if (freeze["system_prompt_sha256"], freeze["schema_sha256"]) != (sha(SYSTEM_PROMPT), schema_sha()):
        raise ValueError("prompt or schema changed after freeze")
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise SystemExit("OPENAI_API_KEY is not set (shell or root .env); no API call made")
    from openai import OpenAI
    client = OpenAI(api_key=key)
    results = {}
    for doc_key in TARGETS:
        identity, pages, raw, _ = load_document(doc_key)
        user = build_user_message(identity.model_dump(), pages)
        if sha(user) != freeze["documents"][doc_key]["user_message_sha256"]:
            raise ValueError(f"{doc_key}: input changed after freeze")
        attempts, res, err = 0, None, None
        started = time.perf_counter()
        while attempts < 2 and res is None:  # one call + at most one retry
            attempts += 1
            try:
                res = client.beta.chat.completions.parse(
                    model=MODEL, temperature=0, max_completion_tokens=MAX_COMPLETION_TOKENS, response_format=LlmProfile,
                    messages=[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}])
            except Exception as exc:  # masked message only; never the key or the document text
                err = f"{type(exc).__name__}: {redact(str(exc))}"
        seconds = round(time.perf_counter() - started, 3)
        entry = {"identity": identity.model_dump(), "attempts": attempts, "seconds": seconds}
        if res is None:
            entry["error"] = err
        else:
            msg = res.choices[0].message
            usage = res.usage
            entry.update({"model": res.model, "system_fingerprint": getattr(res, "system_fingerprint", None),
                          "finish_reason": res.choices[0].finish_reason, "refusal": getattr(msg, "refusal", None),
                          "usage": {"input": usage.prompt_tokens, "output": usage.completion_tokens},
                          "usd": round(usage.prompt_tokens / 1e6 * PRICE_PER_M["input"] +
                                       usage.completion_tokens / 1e6 * PRICE_PER_M["output"], 6)})
            if msg.parsed is not None:
                profile = msg.parsed.model_dump()
                entry["profile"] = profile
                entry["schema_valid"] = True
                entry["verification_vs_llm_input"] = verify_profile(profile, dict(pages))
                entry["verification_vs_raw_pages"] = verify_profile(profile, raw)
            else:
                entry["schema_valid"] = False
        results[doc_key] = entry
    out = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "freeze_sha256": args.freeze_sha256,
           "run_id": str(uuid.uuid4()), "results": results}
    (OUT / "poc-results.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: {x: v.get(x) for x in ("attempts", "seconds", "usage", "usd", "schema_valid", "error")}
                      for k, v in results.items()}, ensure_ascii=False, indent=1))


def main(argv=None):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("prepare")
    s.add_argument("--env-file", type=Path, required=True)
    sub.add_parser("selftest")
    r = sub.add_parser("run")
    r.add_argument("--env-file", type=Path, required=True)
    r.add_argument("--freeze-sha256", required=True)
    args = p.parse_args(argv)
    {"prepare": cmd_prepare, "selftest": cmd_selftest, "run": cmd_run}[args.cmd](args)


if __name__ == "__main__":
    main()
