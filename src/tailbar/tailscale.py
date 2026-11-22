"""Data source: the ``tailscale`` CLI.

Later a LocalAPI client (Unix socket) can provide the same functions.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from tailbar import proc
from tailbar.model import ParseError, TailnetState, parse_status

STATUS_TIMEOUT = 3.0


class TailscaleError(Exception):
    """tailscaled is unreachable, the CLI is missing or returned garbage."""


def get_status(cli: Sequence[str] = ("tailscale",)) -> TailnetState:
    try:
        result = proc.run([*cli, "status", "--json"], timeout=STATUS_TIMEOUT)
    except proc.CommandError as exc:
        raise TailscaleError(str(exc)) from None
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise TailscaleError(f"Invalid JSON from tailscale status: {exc}") from None
    try:
        return parse_status(data)
    except ParseError as exc:
        raise TailscaleError(str(exc)) from None
