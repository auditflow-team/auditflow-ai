"""로컬 Ollama Qwen3-8B 답변 백엔드 (``LocalAnswerBackend`` 구현). 담당: 최윤지. SIMULATION / NOT FOR REGULATORY USE.

근거 답변의 문서 발췌는 회사 밖으로 나가면 안 됩니다 (contracts §0-3, §5-J PROPOSED). 이 백엔드는 같은 기계에서
실행 중인 Ollama에만 연결하며, 조건을 하나라도 만족하지 못하면 **연결하지 않고** ``LocalModelError``를 냅니다
(생성기는 이를 ``UNAVAILABLE``/``LOCAL_MODEL_ERROR``로 바꿈, fail-closed).

연결 조건 (호스트 문자열만 보고 믿지 않음):
1. URL: ``http``만, 호스트는 ``ALLOWED_HOSTS``만, 사용자 정보·경로·쿼리·fragment 없음 (``parse_endpoint``).
2. 실제 목적지: 호스트를 직접 해석해 **모든** 주소가 허용 범위인지 확인하고(하나라도 아니면 거부), 그 IP에 직접
   연결한 뒤 소켓의 실제 상대 주소(``getpeername``)를 다시 확인합니다. ``127.0.0.1``·``localhost``·``::1``은 loopback만,
   ``host.docker.internal``은 loopback 또는 RFC 1918·IPv6 ULA 사설 주소(``DOCKER_HOST_NETWORKS``)만 허용합니다
   (link-local 169.254/16·공인·문서용 대역 제외). 이름 해석은 **요청마다** 다시 하므로 요청 사이에 바뀌어도 걸러집니다.
3. 프록시 없음: ``http.client``를 직접 써서 ``HTTP(S)_PROXY``·``ALL_PROXY`` 환경변수를 읽지 않습니다.
4. 리다이렉트 없음: 200이 아닌 응답(3xx 포함)은 따라가지 않고 오류로 봅니다.
5. 로컬 모델 확인: 호출마다 먼저 ``GET /api/tags``에서 ``qwen3:8b``가 로컬 gguf이고 ``remote_host``·``remote_model``
   (Ollama 클라우드 모델 표시)이 없는지 확인합니다. 확인하지 못하면 ``/api/chat``을 부르지 않습니다.
   ``/api/chat`` 응답도 모델명이 ``qwen3:8b``이고 원격 표시가 없어야 받습니다.

모델 식별자: ``/api/tags``의 ``digest``는 **Ollama manifest digest**이며 가중치(GGUF blob) 파일의 SHA-256이 아닙니다.
확인되면 ``qwen3:8b@sha256:<manifest digest>``로, 확인되지 않으면(없음·형식 불일치) 추측하지 않고 ``qwen3:8b``만 씁니다.

``host.docker.internal``이 사설 주소로 해석된다는 것은 "같은 기계"의 강한 증거이지만 증명은 아닙니다(같은 사설망의 다른
기계일 수도 있음). 이 이름의 해석은 Docker가 정하며, 배포 구조가 바뀌면 다시 검토합니다 (infra/README.md).

로그·예외 메시지에는 질문·근거 원문·응답 본문을 넣지 않습니다 (짧은 사유 코드만).
"""

from __future__ import annotations

from collections.abc import Callable
import http.client
import ipaddress
import json
import re
import socket
import urllib.parse

from rag_service.answer import Completion, LocalModelError

MODEL = "qwen3:8b"
ALLOWED_MODELS = (MODEL,)
ALLOWED_HOSTS = ("127.0.0.1", "localhost", "::1", "host.docker.internal")
LOOPBACK_ONLY_HOSTS = ("127.0.0.1", "localhost", "::1")
# host.docker.internal이 가리킬 수 있는 주소 (loopback 외): RFC 1918 + IPv6 ULA. link-local·공인·문서용 대역은 제외
DOCKER_HOST_NETWORKS = tuple(ipaddress.ip_network(n) for n in
                             ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"))
DEFAULT_PORT = 11434
DEFAULT_TIMEOUT_S = 120.0  # 시작값. 실측 후 조정 (미측정)
MAX_TIMEOUT_S = 600.0
TAGS_TIMEOUT_S = 10.0
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
OPTIONS = {"num_ctx": 8192, "num_predict": 512, "temperature": 0}
DIGEST = re.compile(r"^[0-9a-f]{64}$")
THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


class LocalEndpointRejected(LocalModelError):
    """연결 목적지가 로컬 허용 범위가 아님 (연결하지 않음)."""


class LocalModelNotVerified(LocalModelError):
    """허용 모델이 로컬 gguf로 확인되지 않음 (``/api/chat`` 호출 안 함)."""


def parse_endpoint(url: str) -> tuple[str, int]:
    """허용 URL → (호스트, 포트). 조건 밖이면 ``LocalEndpointRejected`` (사유에 URL을 넣지 않음)."""
    try:
        parts = urllib.parse.urlsplit((url or "").strip())
        host, port = parts.hostname, parts.port
    except ValueError:
        raise LocalEndpointRejected("INVALID_URL") from None
    if parts.scheme != "http":
        raise LocalEndpointRejected("SCHEME_NOT_ALLOWED")
    if parts.username is not None or parts.password is not None:
        raise LocalEndpointRejected("USERINFO_NOT_ALLOWED")
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise LocalEndpointRejected("PATH_NOT_ALLOWED")
    if host not in ALLOWED_HOSTS:
        raise LocalEndpointRejected("HOST_NOT_ALLOWED")
    return host, port or DEFAULT_PORT


def address_allowed(host: str, ip: str) -> bool:
    """해석·연결된 실제 주소가 이 호스트 이름에 허용되는 범위인지."""
    try:
        addr = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return False
    if getattr(addr, "ipv4_mapped", None):
        addr = addr.ipv4_mapped
    if addr.is_loopback:
        return True
    if host in LOOPBACK_ONLY_HOSTS:
        return False
    # host.docker.internal: Docker가 호스트로 넘겨 주는 사설 주소만. ``is_private``는 문서용·벤치마크 대역
    # (203.0.113/24, 198.18/15 등)까지 포함하므로 쓰지 않고 RFC 1918·IPv6 ULA를 명시합니다.
    return any(addr in net for net in DOCKER_HOST_NETWORKS)


class _VerifiedConnection(http.client.HTTPConnection):
    """검증한 IP에 직접 연결하고, 연결 뒤 실제 상대 주소를 다시 확인하는 연결 (프록시를 쓰지 않음)."""

    def __init__(self, host: str, ip: str, port: int, timeout: float):
        super().__init__(ip, port, timeout=timeout)
        self._label = host

    def connect(self):
        super().connect()
        peer = self.sock.getpeername()[0]
        if not address_allowed(self._label, peer):
            self.close()
            raise LocalEndpointRejected("PEER_NOT_ALLOWED")


class OllamaBackend:
    """Ollama Native ``/api/chat`` 백엔드. ``answer_generator_from_env``에서만 운영용으로 만듭니다."""

    runs_locally = True

    def __init__(self, url: str, *, model: str = MODEL, timeout_s: float = DEFAULT_TIMEOUT_S,
                 resolve: Callable = socket.getaddrinfo):
        if model not in ALLOWED_MODELS:
            raise LocalModelNotVerified("MODEL_NOT_ALLOWED")
        if not (0 < float(timeout_s) <= MAX_TIMEOUT_S):
            raise ValueError("timeout out of range")
        self.host, self.port = parse_endpoint(url)
        self.tag, self.timeout_s, self._resolve = model, float(timeout_s), resolve
        self.model = model  # 확인된 manifest digest가 있으면 complete() 뒤 "태그@sha256:…"로 갱신

    # ---------------------------------------------------------------- transport
    def _addresses(self) -> list[str]:
        try:
            infos = self._resolve(self.host, self.port, type=socket.SOCK_STREAM)
        except OSError:
            raise LocalEndpointRejected("RESOLVE_FAILED") from None
        ips = list(dict.fromkeys(info[4][0] for info in infos))
        if not ips or not all(address_allowed(self.host, ip) for ip in ips):
            raise LocalEndpointRejected("ADDRESS_NOT_ALLOWED")
        return ips

    def _connect(self, timeout: float) -> _VerifiedConnection:
        """허용 주소를 차례로 시도 (예: localhost → ::1 거부 시 127.0.0.1). 모든 주소는 미리 허용 범위로 확인됨."""
        for ip in self._addresses():
            conn = _VerifiedConnection(self.host, ip, self.port, timeout)
            try:
                conn.connect()
                return conn
            except LocalEndpointRejected:
                raise
            except OSError:
                conn.close()
        raise LocalModelError("CONNECT_FAILED")

    def _request(self, method: str, path: str, body: dict | None, timeout: float) -> dict:
        conn = self._connect(timeout)
        host_header = f"[{self.host}]" if ":" in self.host else self.host
        headers = {"Host": f"{host_header}:{self.port}", "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            conn.request(method, path, body=data, headers=headers)
            resp = conn.getresponse()
            if resp.status != 200:  # 3xx 리다이렉트도 따라가지 않음
                raise LocalModelError(f"HTTP_{resp.status}")
            raw = resp.read(MAX_RESPONSE_BYTES + 1)
        except LocalModelError:
            raise
        except (OSError, http.client.HTTPException) as exc:  # timeout 포함. 원문 없는 예외 이름만
            raise LocalModelError(f"TRANSPORT_{type(exc).__name__}") from None
        finally:
            conn.close()
        if len(raw) > MAX_RESPONSE_BYTES:
            raise LocalModelError("RESPONSE_TOO_LARGE")
        try:
            out = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise LocalModelError("INVALID_RESPONSE_JSON") from None
        if not isinstance(out, dict):
            raise LocalModelError("INVALID_RESPONSE_JSON")
        return out

    # ---------------------------------------------------------------- model checks
    def verify_local_model(self) -> str:
        """``/api/tags``로 허용 모델이 로컬 gguf임을 확인 → 기록용 식별자. 확인 못 하면 예외 (chat 호출 안 함)."""
        tags = self._request("GET", "/api/tags", None, min(TAGS_TIMEOUT_S, self.timeout_s))
        entries = [m for m in tags.get("models") or [] if isinstance(m, dict)
                   and self.tag in (m.get("name"), m.get("model"))]
        if len(entries) != 1:
            raise LocalModelNotVerified("MODEL_NOT_FOUND")
        (entry,) = entries
        details = entry.get("details") if isinstance(entry.get("details"), dict) else {}
        if entry.get("remote_host") or entry.get("remote_model") or details.get("format") != "gguf":
            raise LocalModelNotVerified("MODEL_NOT_LOCAL")
        digest = entry.get("digest")
        return f"{self.tag}@sha256:{digest}" if isinstance(digest, str) and DIGEST.match(digest) else self.tag

    def complete(self, system: str, user: str, schema: dict) -> Completion:
        model_id = self.verify_local_model()
        self.model = model_id
        body = {
            "model": self.tag, "stream": False, "think": False, "options": dict(OPTIONS),
            "format": schema["json_schema"]["schema"],
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        out = self._request("POST", "/api/chat", body, self.timeout_s)
        if out.get("model") != self.tag or out.get("remote_host") or out.get("remote_model"):
            raise LocalModelNotVerified("RESPONSE_MODEL_MISMATCH")
        message = out.get("message") if isinstance(out.get("message"), dict) else {}
        content = message.get("content")
        if not isinstance(content, str):
            raise LocalModelError("INVALID_RESPONSE_SHAPE")
        content = THINK.sub("", content).strip()
        finish = out.get("done_reason") if out.get("done") is True else "incomplete"
        return Completion(content, finish if isinstance(finish, str) else "incomplete", None, model_id,
                          _int(out.get("prompt_eval_count")), _int(out.get("eval_count")))


def _int(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None
