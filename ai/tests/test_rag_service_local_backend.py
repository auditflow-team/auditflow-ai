"""로컬 Ollama 답변 백엔드(rag_service.local_backend.OllamaBackend) 테스트.

[TEST ONLY] 127.0.0.1의 임시 HTTP 서버(가짜 Ollama)만 씁니다. 실제 Ollama·외부 네트워크·API 키·DB 없음.
외부 주소는 이름 해석 함수를 바꿔 끼워 흉내 내며, 그 경우 연결 전에 거부되는지 확인합니다.
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import threading
import time
import uuid

import pytest

from rag_service import answer as AN
from rag_service import local_backend as LB
from rag_service.evidence import Evidence

DIGEST = "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41"
SECRET_SOURCE = "비공개원문-RM17-라벨대조-기록완전성-ZQX"
QUERY = "질문원문-CAPA-효과성-기준-QQQ"
QUOTE = "라벨 대조 기록 완전성"
EVIDENCE = [Evidence("E1", uuid.uuid4(), "제목원문-TTT", 2, 2, "2. 기준", f"{SECRET_SOURCE} {QUOTE} 기준",
                     ((2, f"{SECRET_SOURCE} {QUOTE} 기준"),), 2)]
SCHEMA = AN.response_schema(["E1"])


def tags(**over):
    entry = {"name": "qwen3:8b", "model": "qwen3:8b", "digest": DIGEST,
             "details": {"format": "gguf", "family": "qwen3", "parameter_size": "8.2B"}}
    entry.update(over)
    return {"models": [entry, {"name": "qwen3:4b", "model": "qwen3:4b", "digest": "1" * 64,
                               "details": {"format": "gguf"}}]}


def chat(content, **over):
    out = {"model": "qwen3:8b", "message": {"role": "assistant", "content": content}, "done": True,
           "done_reason": "stop", "prompt_eval_count": 900, "eval_count": 80}
    out.update(over)
    return out


ANSWER = json.dumps({"answer_status": "ANSWERED", "claims": [
    {"statement": "기준은 라벨 대조 기록 완전성입니다.", "evidence_id": "E1", "quote": QUOTE}]}, ensure_ascii=False)


class FakeOllama:
    """[TEST ONLY] 127.0.0.1 임시 서버. routes[(method, path)] = (status, body_or_bytes, headers, delay_s)."""

    def __init__(self):
        self.routes, self.requests = {}, []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):  # keep test output quiet
                pass

            def _handle(self, method):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                owner.requests.append({"method": method, "path": self.path, "host": self.headers.get("Host"),
                                       "body": json.loads(body) if body else None})
                status, payload, headers, delay = owner.routes.get((method, self.path), (404, {}, {}, 0))
                if delay:
                    time.sleep(delay)
                data = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode()
                try:
                    self.send_response(status)
                    for k, v in headers.items():
                        self.send_header(k, v)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def set(self, method, path, status=200, payload=None, headers=None, delay=0):
        self.routes[(method, path)] = (status, {} if payload is None else payload, headers or {}, delay)

    def paths(self):
        return [(r["method"], r["path"]) for r in self.requests]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def ollama():
    srv = FakeOllama()
    srv.set("GET", "/api/tags", payload=tags())
    srv.set("POST", "/api/chat", payload=chat(ANSWER))
    yield srv
    srv.close()


def backend(srv, host="127.0.0.1", resolve=None, **kw):
    if resolve is None and host == "host.docker.internal":  # emulate Docker Desktop forwarding to host loopback
        resolve = fake_resolve(["127.0.0.1"])
    extra = {"resolve": resolve} if resolve else {}
    h = f"[{host}]" if ":" in host else host
    return LB.OllamaBackend(f"http://{h}:{srv.port}", **extra, **kw)


def fake_resolve(ips):
    def resolve(host, port, type=0):  # noqa: A002 - mirrors socket.getaddrinfo
        return [(None, type, 6, "", (ip, port)) for ip in ips]
    return resolve


def generate(b):
    return AN.LocalAnswerGenerator(b).generate(QUERY, EVIDENCE)


# ---------------------------------------------------------------- request shape / success
def test_chat_request_matches_ollama_native_settings(ollama):
    b = backend(ollama)
    a = generate(b)
    assert (a.status, a.reason) == ("ANSWERED", None)
    assert a.model == f"qwen3:8b@sha256:{DIGEST}" and (a.input_tokens, a.output_tokens) == (900, 80)
    assert ollama.paths() == [("GET", "/api/tags"), ("POST", "/api/chat")]  # verify first, then one call, no retry
    body = ollama.requests[1]["body"]
    assert body["model"] == "qwen3:8b" and body["stream"] is False and body["think"] is False
    assert body["options"] == {"num_ctx": 8192, "num_predict": 512, "temperature": 0}
    assert body["format"] == SCHEMA["json_schema"]["schema"]  # JSON Schema output, evidence_id enum included
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert body["messages"][0]["content"] == AN.SYSTEM_PROMPT
    assert ollama.requests[1]["host"] == f"127.0.0.1:{ollama.port}"


def test_think_block_is_removed_before_parsing(ollama):
    ollama.set("POST", "/api/chat", payload=chat(f"<think>\n추론\n</think>\n{ANSWER}"))
    assert generate(backend(ollama)).status == "ANSWERED"


@pytest.mark.parametrize("digest", [None, "", "abc", "Z" * 64, 12345])
def test_unconfirmed_digest_is_not_guessed(ollama, digest):
    ollama.set("GET", "/api/tags", payload=tags(digest=digest))
    b = backend(ollama)
    c = b.complete(AN.SYSTEM_PROMPT, "q", SCHEMA)
    assert c.model == "qwen3:8b" and b.model == "qwen3:8b"


@pytest.mark.parametrize("host", ["localhost", "host.docker.internal"])
def test_allowed_host_names_connect_to_verified_address(ollama, host):
    a = generate(backend(ollama, host=host))
    assert a.status == "ANSWERED"
    assert ollama.requests[-1]["host"] == f"{host}:{ollama.port}"  # Ollama checks the Host header


# ---------------------------------------------------------------- endpoint / destination
@pytest.mark.parametrize("url", [
    "https://127.0.0.1:11434", "http://example.com:11434", "http://api.openai.com", "http://10.0.0.5:11434",
    "http://0.0.0.0:11434", "http://127.0.0.2:11434", "http://192.168.65.254:11434", "http://LOCALHOST.evil.com",
    "http://user:pw@127.0.0.1:11434", "http://127.0.0.1@example.com:11434", "http://127.0.0.1:11434/v1",
    "http://127.0.0.1:11434/?x=1", "http://127.0.0.1:11434/#f", "ftp://127.0.0.1", "", "127.0.0.1:11434",
    "http://127.0.0.1:99999",
])
def test_url_outside_allowlist_is_rejected(url):
    with pytest.raises(LB.LocalEndpointRejected):
        LB.OllamaBackend(url)


@pytest.mark.parametrize("url, host, port", [
    ("http://127.0.0.1:11434", "127.0.0.1", 11434), ("http://localhost", "localhost", 11434),
    ("http://[::1]:11434/", "::1", 11434), ("http://host.docker.internal:11434", "host.docker.internal", 11434),
])
def test_allowlisted_urls(url, host, port):
    assert LB.parse_endpoint(url) == (host, port)


@pytest.mark.parametrize("host, ip, ok", [
    ("127.0.0.1", "127.0.0.1", True), ("localhost", "::1", True), ("localhost", "::ffff:127.0.0.1", True),
    ("localhost", "192.168.65.254", False), ("::1", "10.0.0.1", False), ("localhost", "8.8.8.8", False),
    ("host.docker.internal", "192.168.65.254", True), ("host.docker.internal", "172.17.0.1", True),
    ("host.docker.internal", "127.0.0.1", True), ("host.docker.internal", "169.254.169.254", False),
    ("host.docker.internal", "8.8.8.8", False), ("host.docker.internal", "0.0.0.0", False),
    ("host.docker.internal", "224.0.0.1", False), ("host.docker.internal", "not-an-ip", False),
    # Python is_private also covers documentation / benchmark ranges; only RFC 1918 + ULA are accepted
    ("host.docker.internal", "203.0.113.7", False), ("host.docker.internal", "198.51.100.1", False),
    ("host.docker.internal", "192.0.2.1", False), ("host.docker.internal", "198.18.0.1", False),
    ("host.docker.internal", "100.64.0.1", False), ("host.docker.internal", "fe80::1", False),
    ("host.docker.internal", "2001:db8::1", False), ("host.docker.internal", "fd00::1", True),
    ("host.docker.internal", "10.255.0.1", True), ("host.docker.internal", "172.32.0.1", False),
])
def test_actual_destination_rules(host, ip, ok):
    assert LB.address_allowed(host, ip) is ok


@pytest.mark.parametrize("host, ips", [
    ("localhost", ["93.184.216.34"]), ("127.0.0.1", ["10.1.2.3"]),
    ("host.docker.internal", ["8.8.8.8"]), ("host.docker.internal", ["169.254.169.254"]),
    ("host.docker.internal", ["127.0.0.1", "8.8.8.8"]),  # one bad address is enough to refuse
    ("host.docker.internal", []),
])
def test_name_resolving_outside_local_range_is_refused_before_connecting(ollama, host, ips):
    b = backend(ollama, host=host, resolve=fake_resolve(ips))
    with pytest.raises(LB.LocalEndpointRejected):
        b.complete(AN.SYSTEM_PROMPT, "q", SCHEMA)
    a = generate(b)
    assert (a.status, a.reason) == ("UNAVAILABLE", "LOCAL_MODEL_ERROR") and ollama.requests == []


def test_resolution_failure_is_refused(ollama):
    def boom(*a, **k):
        raise OSError("dns")
    b = backend(ollama, resolve=boom)
    assert generate(b).reason == "LOCAL_MODEL_ERROR" and ollama.requests == []


def test_peer_address_is_checked_after_connect(ollama, monkeypatch):
    b = backend(ollama, resolve=fake_resolve(["127.0.0.1"]))
    monkeypatch.setattr(b, "_addresses", lambda: ["127.0.0.1"])  # resolution says OK ...
    monkeypatch.setattr(LB, "address_allowed", lambda host, ip: False)  # ... but the actual peer is not allowed
    with pytest.raises(LB.LocalEndpointRejected):
        b.complete(AN.SYSTEM_PROMPT, "q", SCHEMA)
    assert ollama.requests == []


def test_proxy_environment_is_ignored(ollama, monkeypatch):
    proxy = FakeOllama()
    try:
        for var in ("HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy"):
            monkeypatch.setenv(var, f"http://127.0.0.1:{proxy.port}")
        monkeypatch.delenv("NO_PROXY", raising=False)
        monkeypatch.delenv("no_proxy", raising=False)
        assert generate(backend(ollama)).status == "ANSWERED"
        assert proxy.requests == [] and len(ollama.requests) == 2
    finally:
        proxy.close()


@pytest.mark.parametrize("path", ["/api/tags", "/api/chat"])
@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_redirects_are_not_followed(ollama, path, status):
    target = FakeOllama()
    try:
        target.set("GET", "/api/tags", payload=tags())
        target.set("POST", "/api/chat", payload=chat(ANSWER))
        method = "GET" if path == "/api/tags" else "POST"
        ollama.set(method, path, status=status, headers={"Location": f"http://127.0.0.1:{target.port}{path}"})
        a = generate(backend(ollama))
        assert (a.status, a.reason) == ("UNAVAILABLE", "LOCAL_MODEL_ERROR") and target.requests == []
    finally:
        target.close()


# ---------------------------------------------------------------- local model verification (no cloud fallback)
@pytest.mark.parametrize("over", [
    {"remote_host": "https://ollama.com:443"}, {"remote_model": "qwen3:8b"},
    {"details": {"format": "safetensors"}}, {"details": None}, {"details": {}},
])
def test_cloud_or_non_local_model_is_never_called(ollama, over):
    ollama.set("GET", "/api/tags", payload=tags(**over))
    a = generate(backend(ollama))
    assert (a.status, a.reason) == ("UNAVAILABLE", "LOCAL_MODEL_ERROR")
    assert ollama.paths() == [("GET", "/api/tags")]  # /api/chat never reached


@pytest.mark.parametrize("payload", [
    {"models": []}, {"models": [{"name": "qwen3:8b-cloud", "remote_host": "https://ollama.com"}]}, {}, [],
    {"models": [tags()["models"][0], tags()["models"][0]]},  # ambiguous
])
def test_missing_model_is_never_called(ollama, payload):
    ollama.set("GET", "/api/tags", payload=payload)
    assert generate(backend(ollama)).reason == "LOCAL_MODEL_ERROR"
    assert ollama.paths() == [("GET", "/api/tags")]


@pytest.mark.parametrize("over", [{"model": "qwen3:8b-cloud"}, {"model": "gpt-oss:120b-cloud"},
                                  {"remote_host": "https://ollama.com"}, {"remote_model": "qwen3:8b"}, {"model": None}])
def test_chat_answer_from_another_or_remote_model_is_discarded(ollama, over):
    ollama.set("POST", "/api/chat", payload=chat(ANSWER, **over))
    a = generate(backend(ollama))
    assert (a.status, a.reason) == ("UNAVAILABLE", "LOCAL_MODEL_ERROR") and a.claims == ()


@pytest.mark.parametrize("model", ["qwen3:4b", "qwen3.5:9b", "qwen3:8b-cloud", "gpt-4o-mini", ""])
def test_only_qwen3_8b_is_allowed(model):
    with pytest.raises(LB.LocalModelNotVerified):
        LB.OllamaBackend("http://127.0.0.1:11434", model=model)


# Exact key set of a local model entry from the installed Ollama 0.40.16 GET /api/tags (2026-11-13, values shortened).
# Cloud models carry extra "remote_host" / "remote_model" keys (ollama.exe: json:"remote_host,omitempty").
REAL_LOCAL_ENTRY = {
    "name": "qwen3:8b", "model": "qwen3:8b", "modified_at": "2026-11-12T17:55:49.2659925+09:00", "size": 5225388164,
    "digest": DIGEST, "capabilities": ["completion", "tools", "thinking"],
    "details": {"parent_model": "", "format": "gguf", "family": "qwen3", "families": ["qwen3"],
                "parameter_size": "8.2B", "quantization_level": "Q4_K_M", "context_length": 40960,
                "embedding_length": 4096, "runner": "ggml"},
}


def test_real_ollama_tags_shape_is_accepted_as_local(ollama):
    ollama.set("GET", "/api/tags", payload={"models": [dict(REAL_LOCAL_ENTRY)]})
    assert backend(ollama).verify_local_model() == f"qwen3:8b@sha256:{DIGEST}"


@pytest.mark.parametrize("extra", [{"remote_host": "https://ollama.com:443"}, {"remote_model": "qwen3:8b"},
                                   {"remote_host": "https://ollama.com:443", "remote_model": "qwen3:8b"}])
def test_real_tags_shape_with_cloud_fields_is_rejected(ollama, extra):
    ollama.set("GET", "/api/tags", payload={"models": [{**REAL_LOCAL_ENTRY, **extra}]})
    a = generate(backend(ollama))
    assert (a.status, a.reason) == ("UNAVAILABLE", "LOCAL_MODEL_ERROR")
    assert ollama.paths() == [("GET", "/api/tags")]


def sequence_resolve(*ip_lists):
    """[TEST ONLY] name resolution whose answer changes on every request (DNS rebinding); last answer repeats."""
    calls = []

    def resolve(host, port, type=0):  # noqa: A002
        ips = ip_lists[min(len(calls), len(ip_lists) - 1)]
        calls.append(ips)
        return [(None, type, 6, "", (ip, port)) for ip in ips]
    resolve.calls = calls
    return resolve


@pytest.mark.parametrize("host", ["localhost", "host.docker.internal"])
def test_rebinding_between_tags_and_chat_stops_before_chat(ollama, host):
    res = sequence_resolve(["127.0.0.1"], ["93.184.216.34"])
    a = generate(backend(ollama, host=host, resolve=res))
    assert (a.status, a.reason) == ("UNAVAILABLE", "LOCAL_MODEL_ERROR")
    assert ollama.paths() == [("GET", "/api/tags")] and len(res.calls) == 2  # resolved again for /api/chat


@pytest.mark.parametrize("bad", [["8.8.8.8"], ["169.254.169.254"], ["127.0.0.1", "203.0.113.7"]])
def test_rebinding_between_requests_refuses_the_next_request(ollama, bad):
    res = sequence_resolve(["127.0.0.1"], ["127.0.0.1"], bad)
    b = backend(ollama, host="host.docker.internal", resolve=res)
    assert generate(b).status == "ANSWERED"  # first request: tags + chat on a verified local address
    a = generate(b)  # second request: name now resolves outside the local range
    assert (a.status, a.reason) == ("UNAVAILABLE", "LOCAL_MODEL_ERROR")
    assert ollama.paths() == [("GET", "/api/tags"), ("POST", "/api/chat")] and len(res.calls) == 3


# ---------------------------------------------------------------- output failures
@pytest.mark.parametrize("over, reason", [
    ({"done_reason": "length"}, "INCOMPLETE_OUTPUT"),
    ({"done": False}, "INCOMPLETE_OUTPUT"),
    ({"done_reason": None}, "INCOMPLETE_OUTPUT"),
])
def test_truncated_output_is_discarded(ollama, over, reason):
    ollama.set("POST", "/api/chat", payload=chat(ANSWER[:40], **over))
    a = generate(backend(ollama))
    assert (a.status, a.reason) == ("NO_EVIDENCE", reason) and a.claims == ()


@pytest.mark.parametrize("content", ["not json", '{"answer_status": "ANS', "<think>x</think>", ""])
def test_invalid_model_json_is_discarded(ollama, content):
    ollama.set("POST", "/api/chat", payload=chat(content))
    a = generate(backend(ollama))
    assert (a.status, a.reason) == ("NO_EVIDENCE", "INVALID_OUTPUT")


@pytest.mark.parametrize("payload", [b"<html>oops</html>", b"[1, 2]", {"model": "qwen3:8b", "done": True},
                                     {"model": "qwen3:8b", "message": {"content": 5}, "done": True}])
def test_invalid_server_response_is_unavailable(ollama, payload):
    ollama.set("POST", "/api/chat", payload=payload)
    assert generate(backend(ollama)).reason == "LOCAL_MODEL_ERROR"


@pytest.mark.parametrize("status", [400, 404, 500, 503])
def test_http_errors_are_unavailable_without_retry(ollama, status):
    ollama.set("POST", "/api/chat", status=status, payload={"error": SECRET_SOURCE})
    a = generate(backend(ollama))
    assert (a.status, a.reason) == ("UNAVAILABLE", "LOCAL_MODEL_ERROR")
    assert ollama.paths().count(("POST", "/api/chat")) == 1


def test_oversized_response_is_rejected(ollama, monkeypatch):
    monkeypatch.setattr(LB, "MAX_RESPONSE_BYTES", 64)
    assert generate(backend(ollama)).reason == "LOCAL_MODEL_ERROR"


def test_timeout_is_unavailable(ollama):
    ollama.set("POST", "/api/chat", payload=chat(ANSWER), delay=1.5)
    t0 = time.perf_counter()
    a = generate(backend(ollama, timeout_s=0.3))
    assert (a.status, a.reason) == ("UNAVAILABLE", "LOCAL_MODEL_ERROR")
    assert time.perf_counter() - t0 < 1.4 and ollama.paths().count(("POST", "/api/chat")) == 1


def test_unreachable_server_is_unavailable():
    srv = FakeOllama()
    port = srv.port
    srv.close()
    a = generate(LB.OllamaBackend(f"http://127.0.0.1:{port}"))
    assert (a.status, a.reason) == ("UNAVAILABLE", "LOCAL_MODEL_ERROR")


# ---------------------------------------------------------------- logs / error text
def test_logs_and_errors_have_no_question_source_or_response_text(ollama, caplog):
    caplog.set_level(logging.DEBUG)
    errors = []
    for status, payload in [(200, chat(ANSWER)), (500, {"error": SECRET_SOURCE}),
                            (200, chat(f"{SECRET_SOURCE} not json")), (200, b"<" + SECRET_SOURCE.encode() + b">")]:
        ollama.set("POST", "/api/chat", status=status, payload=payload)
        b = backend(ollama)
        generate(b)
        try:
            b.complete(AN.SYSTEM_PROMPT, AN.user_message(QUERY, EVIDENCE), SCHEMA)
        except AN.LocalModelError as exc:
            errors.append(str(exc))
    text = caplog.text + "\n".join(errors)
    for secret in (SECRET_SOURCE, QUERY, "제목원문-TTT", QUOTE, "라벨 대조"):
        assert secret not in text
    assert errors and all(e.isupper() or e.startswith("HTTP_") for e in errors)


# ---------------------------------------------------------------- answer_generator_from_env
@pytest.mark.parametrize("env", [
    {}, {"EVIDENCE_ANSWER_LOCAL_URL": ""}, {"EVIDENCE_ANSWER_LOCAL_URL": "https://api.openai.com/v1"},
    {"EVIDENCE_ANSWER_LOCAL_URL": "http://ollama.com:11434"}, {"EVIDENCE_ANSWER_LOCAL_URL": "http://10.0.0.8:11434"},
    {"EVIDENCE_ANSWER_LOCAL_URL": "http://127.0.0.1:11434", "EVIDENCE_ANSWER_LOCAL_TIMEOUT_S": "0"},
    {"EVIDENCE_ANSWER_LOCAL_URL": "http://127.0.0.1:11434", "EVIDENCE_ANSWER_LOCAL_TIMEOUT_S": "-5"},
    {"EVIDENCE_ANSWER_LOCAL_URL": "http://127.0.0.1:11434", "EVIDENCE_ANSWER_LOCAL_TIMEOUT_S": "abc"},
    {"EVIDENCE_ANSWER_LOCAL_URL": "http://127.0.0.1:11434", "EVIDENCE_ANSWER_LOCAL_TIMEOUT_S": "nan"},
    {"EVIDENCE_ANSWER_LOCAL_URL": "http://127.0.0.1:11434", "EVIDENCE_ANSWER_LOCAL_TIMEOUT_S": "100000"},
])
def test_env_without_valid_local_settings_builds_nothing(env):
    assert AN.answer_generator_from_env(env) is None


@pytest.mark.parametrize("url, host", [("http://host.docker.internal:11434", "host.docker.internal"),
                                       ("http://127.0.0.1:11434", "127.0.0.1")])
def test_env_builds_local_qwen_generator_without_network(url, host, monkeypatch):
    def no_network(*a, **k):
        raise AssertionError("no connection at construction")
    monkeypatch.setattr(LB.socket, "getaddrinfo", no_network)
    gen = AN.answer_generator_from_env({"EVIDENCE_ANSWER_LOCAL_URL": url, "EXTERNAL_LLM_TRANSFER": "deny"})
    from rag_service.simple_answer import SimpleAnswerGenerator
    from rag_focus_eval.v4.backends_v4 import ExperimentOllamaBackend
    assert isinstance(gen, SimpleAnswerGenerator) and isinstance(gen.backend, ExperimentOllamaBackend)
    assert gen.runs_locally is True and gen.model == "qwen3:8b"
    assert (gen.backend._inner.host, gen.backend._inner.port, gen.backend._inner.timeout_s) == (host, 11434, 600.0)
    assert gen.backend.options == {"num_ctx": 16384, "num_predict": 1500, "temperature": 0}


def test_env_rejects_timeout_changes_to_frozen_contract():
    gen = AN.answer_generator_from_env({"EVIDENCE_ANSWER_LOCAL_URL": "http://localhost:11434",
                                        "EVIDENCE_ANSWER_LOCAL_TIMEOUT_S": "45"})
    assert gen is None
    gen = AN.answer_generator_from_env({"EVIDENCE_ANSWER_LOCAL_URL": "http://localhost:11434",
                                        "EVIDENCE_ANSWER_LOCAL_TIMEOUT_S": "600"})
    assert gen.backend._inner.timeout_s == 600.0
