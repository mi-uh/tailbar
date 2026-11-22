import json
from typing import ClassVar

import pytest

from tailbar import localapi


class FakeSocket:
    """Stand-in for a connected AF_UNIX socket used by http.client."""

    instances: ClassVar[list["FakeSocket"]] = []

    def __init__(self, family, type_, response=b"", connect_error=None, send_error=None):
        self.family, self.type = family, type_
        self.response = response
        self.connect_error = connect_error
        self.send_error = send_error
        self.sent = b""
        self.connected_to = None
        self.timeout = None
        self.closed = False
        FakeSocket.instances.append(self)

    def settimeout(self, t):
        self.timeout = t

    def connect(self, path):
        if self.connect_error:
            raise self.connect_error
        self.connected_to = path

    def sendall(self, data):
        if self.send_error:
            raise self.send_error
        self.sent += data

    def makefile(self, mode, *args, **kwargs):
        import io

        return io.BytesIO(self.response)

    def close(self):
        self.closed = True

    # http.client calls setsockopt for TCP_NODELAY on TCP only; be lenient.
    def setsockopt(self, *args):
        pass


def http_response(status: int, body: bytes | str, reason: str = "X") -> bytes:
    if isinstance(body, str):
        body = body.encode()
    return (
        f"HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\n"
        f"Content-Length: {len(body)}\r\n\r\n"
    ).encode() + body


@pytest.fixture
def fake_socket(monkeypatch):
    FakeSocket.instances = []
    settings = {}

    def factory(family, type_):
        return FakeSocket(family, type_, **settings)

    monkeypatch.setattr(localapi.socket, "socket", factory)
    return settings


def parse_request(raw: bytes) -> tuple[str, dict[str, str], bytes]:
    head, _, body = raw.partition(b"\r\n\r\n")
    lines = head.decode().split("\r\n")
    headers = {}
    for line in lines[1:]:
        name, _, value = line.partition(":")
        headers[name.strip().lower()] = value.strip()
    return lines[0], headers, body


PREFS_OK = json.dumps({"ControlURL": "https://controlplane.tailscale.com", "WantRunning": True})


def test_patch_request_shape(fake_socket):
    fake_socket["response"] = http_response(200, PREFS_OK)
    prefs = localapi.edit_prefs({"WantRunning": True, "WantRunningSet": True}, timeout=2)
    assert prefs["WantRunning"] is True

    sock = FakeSocket.instances[0]
    assert sock.family == localapi.socket.AF_UNIX
    assert sock.connected_to == "/var/run/tailscale/tailscaled.sock"
    assert sock.timeout == 2
    assert sock.closed

    request_line, headers, body = parse_request(sock.sent)
    assert request_line == "PATCH /localapi/v0/prefs HTTP/1.1"
    assert headers["host"] == "local-tailscaled.sock"
    assert headers["content-type"] == "application/json"
    assert "origin" not in headers and "referer" not in headers  # tailscaled rejects those
    assert json.loads(body) == {"WantRunning": True, "WantRunningSet": True}


def test_custom_socket_path(fake_socket):
    fake_socket["response"] = http_response(200, PREFS_OK)
    localapi.edit_prefs({}, socket_path="/run/ts/x.sock")
    assert FakeSocket.instances[0].connected_to == "/run/ts/x.sock"


@pytest.mark.parametrize(
    ("status", "body", "message"),
    [
        (403, "prefs write access denied\n", "HTTP 403: prefs write access denied"),
        (400, '{"Error": "bad prefs"}\n', "HTTP 400: bad prefs"),
        (405, "unsupported method", "HTTP 405"),
        (500, "", "HTTP 500: no message"),
        (200, "<html>nope</html>", "not JSON"),
        (200, "[1, 2]", "not an object"),
    ],
)
def test_unexpected_responses(fake_socket, status, body, message):
    fake_socket["response"] = http_response(status, body)
    with pytest.raises(localapi.LocalAPIError, match=message):
        localapi.edit_prefs({"WantRunning": True, "WantRunningSet": True})


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"connect_error": FileNotFoundError()}, "Socket not found"),
        ({"connect_error": PermissionError()}, "No access to socket"),
        ({"connect_error": ConnectionRefusedError()}, "connection failed"),
        ({"connect_error": TimeoutError()}, "timed out"),
        ({"send_error": BrokenPipeError()}, "connection failed"),
        ({"response": b""}, "connection failed"),  # server closed without answer
        ({"response": b"garbage\r\n\r\n"}, "connection failed"),
    ],
)
def test_transport_errors(fake_socket, settings, message):
    fake_socket.update(settings)
    with pytest.raises(localapi.LocalAPIError, match=message):
        localapi.edit_prefs({})
    assert FakeSocket.instances[0].closed


def test_oversized_response(fake_socket, monkeypatch):
    monkeypatch.setattr(localapi, "MAX_RESPONSE", 10)
    fake_socket["response"] = http_response(200, PREFS_OK)
    with pytest.raises(localapi.LocalAPIError, match="too large"):
        localapi.edit_prefs({})


def test_set_want_running_verifies_result(fake_socket):
    fake_socket["response"] = http_response(200, PREFS_OK)
    localapi.set_want_running(True)
    assert json.loads(parse_request(FakeSocket.instances[0].sent)[2]) == {
        "WantRunning": True,
        "WantRunningSet": True,
    }


@pytest.mark.parametrize("prefs", ['{"WantRunning": false}', "{}", '{"WantRunning": "yes"}'])
def test_set_want_running_rejects_unexpected_prefs(fake_socket, prefs):
    fake_socket["response"] = http_response(200, prefs)
    with pytest.raises(localapi.LocalAPIError, match="WantRunning not applied"):
        localapi.set_want_running(True)


@pytest.mark.parametrize(
    ("cli", "path"),
    [
        (["tailscale"], localapi.DEFAULT_SOCKET),
        (["tailscale", "--socket=/run/x.sock"], "/run/x.sock"),
        (["tailscale", "--socket", "/run/y.sock"], "/run/y.sock"),
        (["tailscale", "--socket="], localapi.DEFAULT_SOCKET),
        (["tailscale", "--socket"], localapi.DEFAULT_SOCKET),
    ],
)
def test_socket_path_from_cli(cli, path):
    assert localapi.socket_path_from_cli(cli) == path


def test_no_real_socket_is_ever_opened(fake_socket):
    """Guard: the fixture really replaces socket creation."""
    fake_socket["connect_error"] = FileNotFoundError()
    with pytest.raises(localapi.LocalAPIError):
        localapi.edit_prefs({}, socket_path="/definitely/not/real")
    assert len(FakeSocket.instances) == 1
