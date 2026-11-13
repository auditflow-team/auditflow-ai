"""Synthetic development fixtures only: no final workbook, DB, GPU or provider calls."""
import json
from types import SimpleNamespace
import uuid

import numpy as np
import pytest

from rag_gold_v2 import final_candidates as fc
from rag_step2.corpus import Corpus, CorpusDocument, CorpusChunk, DocRef
from rag_step2.retriever import Retriever
from rag_step2.scope import Scope


def gold_record(qid="FIX-1", **kwargs):
    return {"query_id": qid, "query": "개발용 절차 자료 요청", "split": "final", "source_dataset": "final_v1",
            "relevant_doc_ids": "D01", "hard_negative_doc_ids": "D02", "metadata_filters": "{}", **kwargs}


def source(records=None):
    return {"provenance": {"source_commit": "development-fixture", "source_path": "generated-in-test",
        "source_sha256": "fixture-sha", "raw_text_contract_evidence": "synthetic test fixture"},
        "records": records or [{"question_id": "FIX-1", "raw_text": "P-01 절차서를 보여 주세요."}]}


def llm(items=None, raises=False):
    from app.action_items.extraction import LlmActionItem, LlmExtraction
    if items is None:
        items = [LlmActionItem(title="개발 절차", description="P-01 절차서를 보여 주세요.", evidence_type_codes=["SOP"],
                              product_code="P-01", lot_code=None, change_number=None)]
    class Fake:
        model = "fake-development-only"
        def __init__(self): self.calls = []
        def parse(self, system, user, schema):
            self.calls.append((system, user, schema))
            if raises:
                raise RuntimeError("SECRET SDK PAYLOAD")
            return LlmExtraction(items=items)
    return Fake()


@pytest.fixture
def corpus():
    chunks = []
    for i in range(1, 14):
        doc = CorpusDocument(DocRef(uuid.UUID(int=i), "1", str(i) * 64), f"D{i:02}", f"개발 제목 {i}",
                             "P-01" if i <= 10 else "P-02", None, None)
        chunks.append(CorpusChunk(doc, 0, 1, 1, None, "개발 본문", f"절차 자료 {i}"))
    vectors = np.zeros((13, 1024), dtype=np.float32)
    vectors[:, 0] = 1
    return Corpus("development", "fixture", "fixture", tuple(chunks), vectors)


def test_final_loader_rejects_mixed_and_duplicate_ids():
    rows = fc.parse_final_records([gold_record(), gold_record("OLD", split="dev")], ("FIX-1",))
    assert len(rows) == 1
    for records in ([gold_record(), gold_record()], [gold_record("OTHER")], []):
        with pytest.raises(fc.GateError): fc.parse_final_records(records, ("FIX-1",))
    with pytest.raises(fc.GateError):
        fc.parse_final_records([gold_record(source_dataset="gold_v2")], ("FIX-1",))


def test_workbook_hash_gate_before_parser(tmp_path):
    path = tmp_path / "bad.xlsx"
    path.write_bytes(b"not authorized workbook")
    with pytest.raises(fc.GateError, match="hash mismatch"): fc.load_final(path)


@pytest.mark.parametrize("field", ["gold_scope", "metadata_filters", "answer", "evidence", "hard_negatives", "relevant_doc_ids"])
def test_raw_boundary_rejects_gold_before_provider(field):
    raw = source()
    raw["records"][0][field] = "SECRET GOLD"
    fake = llm()
    with pytest.raises(fc.GateError): fc.freeze_inputs(raw, fake, ("FIX-1",))
    assert not fake.calls


def test_provider_receives_only_raw_string_stable_ids_and_versions():
    raw, fake = source(), llm()
    result = fc.freeze_inputs(raw, fake, ("FIX-1",))
    assert fake.calls[0][1] == raw["records"][0]["raw_text"]
    item = result["action_items"][0]
    again = fc.freeze_inputs(raw, llm(), ("FIX-1",))["action_items"][0]
    assert item["action_item_id"] == again["action_item_id"]
    assert item["status"] == "READY"
    assert result["prompt_version"] == "action-item-extraction/v2.1.1"
    assert result["METHOD_VERSION"] == "request-text/v2.1-original-span-ids"
    assert "SECRET GOLD" not in json.dumps(result)


def test_failures_and_empty_extractions_are_retained():
    failed = fc.freeze_inputs(source(), llm(raises=True), ("FIX-1",))
    assert failed["questions"][0]["status"] == "EXTRACTION_FAILED"
    assert failed["questions"][0]["action_item_ids"] == []
    assert "SECRET SDK PAYLOAD" not in json.dumps(failed)
    empty = fc.freeze_inputs(source(), llm(items=[]), ("FIX-1",))
    assert empty["questions"][0]["status"] == "NO_ACTION_ITEMS"


def test_duplicate_merge_and_multiple_department_mapping():
    from app.action_items.extraction import LlmActionItem
    value = LlmActionItem(title="개발", description="P-01 절차서를 보여 주세요.",
             evidence_type_codes=["SOP"], product_code="P-01", lot_code=None, change_number=None)
    merged = fc.freeze_inputs(source(), llm([value, value]), ("FIX-1",))
    assert len(merged["action_items"]) == 1
    other = value.model_copy(update={"evidence_type_codes": ["SOP", "MBR"]})
    multi = fc.freeze_inputs(source(), llm([other]), ("FIX-1",))
    assert len(multi["action_items"]) == 2
    assert len({i["action_item_id"] for i in multi["action_items"]}) == len(multi["action_items"])
    assert multi["question_metrics"] is None


def test_null_and_scope_gate_survive_without_search():
    raw = source([{"question_id": "FIX-1", "raw_text": "P-01 절차서를 보여 주세요.\nP-02 기록도 보여 주세요."}])
    from app.action_items.extraction import LlmActionItem
    items = [LlmActionItem(title="개발", description="P-01 절차서를 보여 주세요.", evidence_type_codes=c,
                 product_code=None, lot_code=None, change_number=None) for c in (["SOP"], ["MBR"])]
    result = fc.freeze_inputs(raw, llm(items), ("FIX-1",))
    assert all(i["status"] == "GATE_BLOCKED" for i in result["action_items"])
    gold = fc.parse_final_records([gold_record()], ("FIX-1",))
    def forbidden(*args): raise AssertionError("blocked rows must never reach retrieval")
    report = fc.secondary_report(result, gold, forbidden, {})
    assert len(report["questions"]) == 1
    assert all(r["extracted"] is None for r in report["per_query"]["secondary_action_items"].values())
    assert report["question_metrics"] is None


def test_e16_b0_and_b2_contract_with_ties_and_scope(corpus):
    from rag_gold_v2 import cerrf, ce5
    qv = corpus.vectors[0]
    retr = Retriever(corpus, lambda _: qv)
    base = fc.rank_inputs(retr, "절차 자료", Scope(product_code="P-01"))
    assert base["ranking"] == [corpus.chunks[p].document.doc_key for p, _ in retr.rank_chunks("절차 자료", "hybrid_doc", Scope(product_code="P-01"), 50)]
    assert len(base["ranking"]) == 10
    labels = {"relevant": ["D01"], "hard_negatives": ["D02"]}
    docs = {c.document.doc_key: c.document for c in corpus.chunks}
    scores = [0.] * 10
    cell = fc.finish_cell(base, scores, labels, docs, Scope())
    assert cell["A"]["base"]["ranking"] == base["ranking"]
    expected = cerrf.cerrf_order(ce5.cerrf_rows(base["ranking"], base["list_rank"]), cerrf.ce_ranks(base["ranking"], dict(zip(base["ranking"], scores))))
    assert cell["B"]["cerrf"]["ranking"] == expected
    assert cell["A"]["base"]["recall@10"] == cell["B"]["cerrf"]["recall@10"]
    assert set(cell["B"]["cerrf"]["ranking"]) == set(base["ranking"])
    with pytest.raises(fc.GateError): fc.finish_cell(base, [float('nan')] * 10, labels, docs, Scope())


def test_end_to_end_primary_and_secondary_development_only(corpus):
    rows = fc.parse_final_records([gold_record()], ("FIX-1",))
    docs = {c.document.doc_key: c.document for c in corpus.chunks}
    retr = Retriever(corpus, lambda _: corpus.vectors[0])
    calls = []
    def search(query, scope):
        calls.append((query, scope))
        base = fc.rank_inputs(retr, query, scope)
        return base, [float(i) for i in range(len(base["ranking"][:10]))]
    primary = fc.primary_report(rows, search, docs)
    assert set(primary["per_query"]["final"]["FIX-1"]) >= {"off", "on", "query"}
    assert len(calls) == 2
    inputs = fc.freeze_inputs(source(), llm(), ("FIX-1",))
    secondary = fc.secondary_report(inputs, rows, search, docs)
    entry = next(iter(secondary["per_query"]["secondary_action_items"].values()))
    assert entry["query"] == inputs["action_items"][0]["request_text"]
    assert entry["gold_query"] == rows[0]["query"]
    assert set(entry["extracted"]) == {"A", "B"}
    assert "off" not in entry and "on" not in entry
    assert secondary["primary_adoption_eligible"] is False
    assert len(calls) == 3


def test_no_overwrite_even_receipt(tmp_path):
    path = tmp_path / "report.json"
    fc.write_once(path, {"value": 1})
    before = path.read_bytes()
    with pytest.raises(FileExistsError): fc.write_once(path, {"value": 2})
    assert path.read_bytes() == before


def test_security_and_corpus_guards():
    fc.tracing_disabled({"OTEL_SDK_DISABLED": "true", "LANGCHAIN_TRACING_V2": "false"})
    for env in ({}, {"OTEL_SDK_DISABLED": "true", "LANGCHAIN_TRACING_V2": "true"},
                {"OTEL_SDK_DISABLED": "true", "OPENAI_BASE_URL": "https://unknown.invalid"}):
        with pytest.raises(fc.GateError): fc.tracing_disabled(env)
    from rag_service.compat import STEP1_MODEL_TAG
    fp = {**fc.EXPECTED_CORPUS, "model_tag": STEP1_MODEL_TAG, "chunker_version": "structure-v1-800"}
    fc.check_corpus(fp)
    with pytest.raises(fc.GateError): fc.check_corpus({**fp, "documents": 110})


def test_verify_base_code_detects_changed_operational_source(tmp_path, monkeypatch):
    """Current-code contract of the frozen-source gate, on a generated repo (no dependency on old commits).

    Whether the real experiments used code_commit 7542894 is a historical fact checked by the explicit
    reproducibility check `scripts/rag_final_repro_check.py` (needs full git history), not by regular CI.
    """
    import subprocess
    git = lambda *a: subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)
    git("init", "-q")
    git("config", "core.autocrlf", "false")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg/frozen.py").write_bytes(b"VALUE = 1\nOTHER = 2\n")
    git("add", ".")
    git("-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid", "commit", "-q", "-m", "fixture")
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tmp_path, text=True).strip()
    monkeypatch.setattr(fc, "ROOT", tmp_path)
    monkeypatch.setattr(fc, "CODE_COMMIT", commit)
    monkeypatch.setattr(fc, "BASE_FILES", ("pkg/frozen.py",))
    fc.verify_base_code()                                              # identical
    (tmp_path / "pkg/frozen.py").write_bytes(b"VALUE = 1\r\nOTHER = 2\r\n")
    fc.verify_base_code()                                              # CRLF checkout of the same content
    (tmp_path / "pkg/frozen.py").write_bytes(b"VALUE = 9\nOTHER = 2\n")
    with pytest.raises(fc.GateError, match="pkg/frozen.py"):
        fc.verify_base_code()                                          # real change is refused


def test_nonempty_gold_scope_adapter_uses_existing_pair_contract(corpus):
    from rag_step2.scope import scope_from_gold
    rows = fc.parse_final_records([gold_record(metadata_filters=json.dumps({"product_id": "P-01", "document_type": "SOP"}))], ("FIX-1",))
    retr = Retriever(corpus, lambda _: corpus.vectors[0])
    scopes = []
    def search(query, scope):
        scopes.append(scope)
        base = fc.rank_inputs(retr, query, scope)
        return base, [0.] * len(base["ranking"][:10])
    docs = {c.document.doc_key: c.document for c in corpus.chunks}
    report = fc.primary_report(rows, search, docs)
    expected, excluded = scope_from_gold(tuple(rows[0]["gold_filters"].items()))
    assert scopes == [Scope(), expected]
    assert len(report["per_query"]["final"]["FIX-1"]["on"]["A"]["base"]["ranking"]) == 10
    assert report["per_query"]["final"]["FIX-1"]["excluded_gold_filter_keys"] == list(excluded)


def test_snapshot_capture_reuses_operational_payload(monkeypatch):
    from app.action_items import openai_client
    from app.action_items.extraction import LlmExtraction
    calls = []
    response = SimpleNamespace(model="gpt-5.4-mini-test-snapshot", id="fixture-id", created=1,
        choices=[SimpleNamespace(message=SimpleNamespace(refusal=None, parsed=LlmExtraction(items=[])))])
    def parse(**kwargs):
        calls.append(kwargs)
        return response
    client = SimpleNamespace(beta=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(parse=parse))), max_retries=2)
    def init(self, model=None, api_key=None):
        self._client, self.model = client, model
    monkeypatch.setattr(openai_client.OpenAIStructuredLLM, "__init__", init)
    adapter = fc.SnapshotLLM()
    assert adapter.parse("fixture system", "fixture raw request", LlmExtraction).items == []
    assert calls == [{"model": "gpt-5.4-mini", "messages": [{"role": "system", "content": "fixture system"},
                     {"role": "user", "content": "fixture raw request"}], "response_format": LlmExtraction, "temperature": 0}]
    assert client.max_retries == 0
    assert adapter.response_metadata[0]["model"] == "gpt-5.4-mini-test-snapshot"


def test_readiness_and_hash_gates_before_execution(tmp_path, monkeypatch):
    # The frozen-source gate has its own test above; patch it before freezing so this test checks only the
    # readiness/hash gates and does not depend on old commits being present in a shallow CI clone.
    monkeypatch.setattr(fc, "verify_base_code", lambda: None)
    config = tmp_path / "config.json"
    fc.freeze_config(config)
    receipt = tmp_path / "readiness.json"
    fc.write_once(receipt, {"preregistration_committed": False})
    monkeypatch.setattr(fc, "tracing_disabled", lambda: None)
    monkeypatch.setattr(fc.subprocess, "check_output", lambda *a, **k: b"")
    args = SimpleNamespace(config=config, config_sha256=fc.sha(config.read_bytes()), readiness=receipt)
    with pytest.raises(fc.GateError, match="Readiness"): fc.validate_execution(args)
    args.config_sha256 = "incorrect"
    with pytest.raises(fc.GateError, match="hash mismatch"): fc.validate_execution(args)


def test_step3_success_and_fixed_context_preserve_original():
    original = source()
    result = fc.freeze_inputs(original, llm(), ("FIX-1",))
    q = result["questions"][0]
    assert q["query"] == original["records"][0]["raw_text"]
    assert q["raw_text_sha256"] == fc.sha(q["query"].encode())
    assert q["success"] is True and q["outcome"] == "SUCCESS"
    assert q["action_item_count"] == 1 and q["request_text"]
    assert q["model_call_count"] == 1
    assert q["auditor_id"] == result["fixed_context"]["auditor_id"] == fc.FIXED_AUDITOR_ID
    assert result["summary"] == {"total": 1, "attempted": 1, "success": 1, "failed": 0,
                                 "not_executed": 0, "failure_type_counts": {}}


def test_step3_zero_multiple_and_missing_text_fail():
    empty = fc.freeze_inputs(source(), llm(items=[]), ("FIX-1",))
    assert empty["questions"][0]["failure_reasons"] == ["ZERO_ACTION_ITEMS"]
    from app.action_items.extraction import LlmActionItem
    item = LlmActionItem(title="fixture", description="P-01 절차서를 보여 주세요.",
           evidence_type_codes=["SOP", "MBR"], product_code="P-01", lot_code=None, change_number=None)
    multi = fc.freeze_inputs(source(), llm([item]), ("FIX-1",))
    assert multi["questions"][0]["action_item_count"] == 2
    assert multi["questions"][0]["success"] is False
    assert "MULTIPLE_ACTION_ITEMS" in multi["questions"][0]["failure_reasons"]
    too_long = source([{"question_id": "FIX-1", "raw_text": "개발 원문 " * 1000}])
    missing = fc.freeze_inputs(too_long, llm(), ("FIX-1",))
    assert missing["questions"][0]["success"] is False
    assert {"REQUEST_TEXT_MISSING", "GATE_BLOCKING"} <= set(missing["questions"][0]["failure_reasons"])


def test_step3_systemic_error_does_not_fake_remaining_attempts():
    class AuthenticationError(Exception): pass
    class Failed:
        model = "fake"
        calls = 0
        def parse(self, *args):
            self.calls += 1
            raise AuthenticationError("secret must not be serialized")
    raw = source([{"question_id": "FIX-1", "raw_text": "개발 요청1"},
                  {"question_id": "FIX-2", "raw_text": "개발 요청2"}])
    fake = Failed()
    events = []
    result = fc.freeze_inputs(raw, fake, ("FIX-1", "FIX-2"), on_question=lambda q, items: events.append(q))
    assert fake.calls == 1 and len(events) == 2
    assert result["questions"][0]["success"] is False
    assert result["questions"][1]["success"] is None
    assert result["questions"][1]["status"] == "NOT_EXECUTED"
    assert result["summary"]["failed"] == 1 and result["summary"]["not_executed"] == 1
    assert "secret must not be serialized" not in json.dumps(result)


def test_step3_per_question_parse_failure_continues_without_retry():
    raw = source([{"question_id": "FIX-1", "raw_text": "개발 요청1"},
                  {"question_id": "FIX-2", "raw_text": "개발 요청2"}])
    fake = llm(raises=True)
    result = fc.freeze_inputs(raw, fake, ("FIX-1", "FIX-2"))
    assert len(fake.calls) == 2
    assert result["summary"]["failed"] == 2 and result["summary"]["not_executed"] == 0
    assert result["summary"]["failure_type_counts"] == {"MODEL_OR_PARSE_FAILURE": 2}
