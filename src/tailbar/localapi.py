"""Minimal client for tailscaled's LocalAPI over its Unix socket.

IMPORTANT: the LocalAPI is NOT a stable public API. The ``tailscale`` CLI is
the supported interface. tailbar only uses one endpoint (``PATCH prefs``) to
set WantRunning without the flag-revert check of ``tailscale up``. Every
caller must treat *any* failure or unexpected answer as "LocalAPI not usable"
and fall back to the CLI (see :mod:`tailbar.actions`).

Behaviour verified against tailscale/tailscale source, tag v1.104.7
(tag object fb3b9b2964ace04490fbd65d4f26a0eaf362131f, commit
cbc74fe48ef1b1649f69a4d9a602319427e25102), and main@87b3a5ff2635a6b74c7fab34dce108d81e1e5317:

- ipn/localapi/localapi.go, ``servePrefs``: PATCH decodes ``ipn.MaskedPrefs``,
  needs PermitWrite (else 403 "prefs write access denied"), bad JSON -> 400,
  EditPrefs error -> 400 ``{"Error": ...}``, success -> 200 with the new
  ``ipn.Prefs`` as JSON.
- ipn/localapi/localapi.go, ``ServeHTTP``/``validHost``: requests with a
  Referer or Origin header are rejected; Host must be empty or
  ``apitype.LocalAPIHost``.
- client/tailscale/apitype/apitype.go: ``LocalAPIHost = "local-tailscaled.sock"``.
- client/local/local.go, ``EditPrefs``: ``PATCH /localapi/v0/prefs``, expects 200.
  (Marked "API maturity: stable" there, but only for the Go client package.)
- ipn/prefs.go: ``MaskedPrefs`` embeds ``Prefs`` -> ``{"WantRunning": true,
  "WantRunningSet": true}``.
- paths/paths.go, ``DefaultTailscaledSocket``: ``/var/run/tailscale/tailscaled.sock``
  on Linux.
- ipn/ipnserver/server.go ``actor.Permissions`` + ipn/ipnauth/ipnauth.go
  ``IsReadonlyConn``: over the Unix socket, root and the configured operator
  (``tailscale set --operator=$USER``) get write access.
"""

from __future__ import annotations

import http.client
import json
import socket
from collections.abc import Sequence
from typing import Any

DEFAULT_SOCKET = "/var/run/tailscale/tailscaled.sock"
LOCALAPI_HOST = "local-tailscaled.sock"
PREFS_PATH = "/localapi/v0/prefs"
TIMEOUT = 5.0
MAX_RESPONSE = 1 << 20  # prefs are a few KiB; refuse to buffer anything absurd


class LocalAPIError(Exception):
    """LocalAPI unreachable or answered unexpectedly – use the CLI instead."""


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, socket_path: str, timeout: float) -> None:
        # The host only ends up in the Host header, which tailscaled validates.
        super().__init__(LOCALAPI_HOST, timeout=timeout)
        self._socket_path = socket_path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(self.timeout)
            sock.connect(self._socket_path)
        except BaseException:
            sock.close()
            raise
        self.sock = sock


def socket_path_from_cli(cli: Sequence[str]) -> str:
    """Honour a ``--socket`` flag in the configured ``tailscale`` command."""
    args = list(cli)
    for i, arg in enumerate(args):
        if arg.startswith("--socket="):
            return arg.split("=", 1)[1] or DEFAULT_SOCKET
        if arg == "--socket" and i + 1 < len(args):
            return args[i + 1]
    return DEFAULT_SOCKET


def edit_prefs(
    masked_prefs: dict[str, Any],
    *,
    socket_path: str = DEFAULT_SOCKET,
    timeout: float = TIMEOUT,
) -> dict[str, Any]:
    """``PATCH /localapi/v0/prefs`` and return the resulting prefs object."""
    body = json.dumps(masked_prefs).encode()
    conn = _UnixHTTPConnection(socket_path, timeout)
    try:
        conn.request(
            "PATCH",
            PREFS_PATH,
            body=body,
            # No Origin/Referer: tailscaled rejects those (browser CSRF guard).
            headers={"Content-Type": "application/json"},
        )
        resp = conn.getresponse()
        raw = resp.read(MAX_RESPONSE + 1)
        status = resp.status
    except FileNotFoundError:
        raise LocalAPIError(f"Socket not found: {socket_path}") from None
    except PermissionError:
        raise LocalAPIError(f"No access to socket: {socket_path}") from None
    except TimeoutError:
        raise LocalAPIError(f"LocalAPI call timed out ({timeout:g} s)") from None
    except (OSError, http.client.HTTPException) as exc:
        raise LocalAPIError(f"LocalAPI connection failed: {exc}") from None
    finally:
        conn.close()

    if len(raw) > MAX_RESPONSE:
        raise LocalAPIError("LocalAPI response too large")
    text = raw.decode("utf-8", errors="replace").strip()
    if status != 200:
        detail = text
        try:
            err = json.loads(text)
            if isinstance(err, dict) and isinstance(err.get("Error"), str):
                detail = err["Error"]
        except json.JSONDecodeError:
            pass
        raise LocalAPIError(f"LocalAPI HTTP {status}: {detail or 'no message'}")
    try:
        prefs = json.loads(text)
    except json.JSONDecodeError:
        raise LocalAPIError("LocalAPI response is not JSON") from None
    if not isinstance(prefs, dict):
        raise LocalAPIError("LocalAPI response is not an object")
    return prefs


def set_want_running(
    want: bool, *, socket_path: str = DEFAULT_SOCKET, timeout: float = TIMEOUT
) -> None:
    """Set WantRunning and verify that the returned prefs reflect it."""
    prefs = edit_prefs(
        {"WantRunning": want, "WantRunningSet": True},
        socket_path=socket_path,
        timeout=timeout,
    )
    if prefs.get("WantRunning") is not want:
        raise LocalAPIError("Unexpected LocalAPI response: WantRunning not applied")
