"""Output formatters for status bars.

v1 ships only ``waybar``. A new bar (i3blocks, polybar, plain, ...) is added by
subclassing :class:`Formatter` and registering it in :data:`FORMATTERS`; the
bar-independent helpers below (labels, relative times, icon selection) can be
reused.
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from datetime import datetime

from tailbar.config import Config
from tailbar.model import Peer, Status, TailnetState
from tailbar.text import clean

NAME_LIMIT = 48

STATUS_LABELS: dict[Status, str] = {
    Status.CONNECTED: "connected",
    Status.EXIT_NODE: "connected via exit node",
    Status.DISCONNECTED: "disconnected",
    Status.NEEDS_LOGIN: "login required",
    Status.STARTING: "starting …",
    Status.ERROR: "error",
}

# Status -> key in Config.icons. Keys missing from the config fall back to
# the "disconnected" icon (see Config.icon).
STATUS_ICONS: dict[Status, str] = {
    Status.CONNECTED: "connected",
    Status.EXIT_NODE: "exit_node",
    Status.DISCONNECTED: "disconnected",
    Status.NEEDS_LOGIN: "needs_login",
    Status.STARTING: "starting",
    Status.ERROR: "error",
}

ADMIN_URL = "https://login.tailscale.com/admin/machines"


# ------------------------------------------------------------------ shared helpers


def relative_time(then: datetime, now: datetime) -> str:
    """ "X ago" phrase, e.g. ``5 min ago``."""
    seconds = max(0, int((now - then).total_seconds()))
    if seconds < 60:
        return "< 1 min ago"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    if seconds < 86400:
        return f"{seconds // 3600} h ago"
    days = seconds // 86400
    return "1 day ago" if days == 1 else f"{days} days ago"


def connection_label(peer: Peer, now: datetime) -> str:
    """``direct`` / ``relay fra`` for online peers, last-seen phrase for offline ones."""
    if peer.is_self:
        return "" if peer.online else "disconnected"
    if not peer.online:
        if peer.last_seen is None:
            return "last seen: unknown"
        return f"last seen {relative_time(peer.last_seen, now)}"
    if peer.direct:
        return "direct"
    return f"relay {clean(peer.relay, 16)}" if peer.relay else "relay"


def bar_text(
    state: TailnetState, config: Config, escape: Callable[[str], str] = lambda s: s
) -> str:
    """Icon (+ exit node short name) + number of online devices for the bar.

    ``escape`` is applied to the untrusted exit node name (e.g. Pango escaping);
    the icon comes from the user's config and may contain markup on purpose.
    """
    status = state.status
    icon = config.icon(STATUS_ICONS[status])
    if status is Status.EXIT_NODE and state.exit_node is not None:
        name = escape(clean(state.exit_node.name, 24))
        return f"{icon} {name} {len(state.online_devices)}"
    if status is Status.CONNECTED:
        return f"{icon} {len(state.online_devices)}"
    return icon


def peer_rows(peers: Sequence[Peer], now: datetime) -> list[tuple[str, ...]]:
    """Cleaned table cells per peer: marker, name, OS, IPv4, connection."""
    return [
        (
            "●" if p.online else "○",
            (clean(p.name, NAME_LIMIT) or "?")
            + (" (this device)" if p.is_self else "")
            + (" (exit node)" if p.exit_node else ""),
            clean(p.os, 16),
            clean(p.ipv4),
            connection_label(p, now),
        )
        for p in peers
    ]


def align(rows: Sequence[Sequence[str]]) -> list[str]:
    """Left-align columns (two spaces apart); the last column is not padded."""
    if not rows:
        return []
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]) - 1)]
    return [
        "  ".join([c.ljust(w) for c, w in zip(row, widths, strict=False)] + [row[-1]]).rstrip()
        for row in rows
    ]


# ----------------------------------------------------------------------- interface


class Formatter(ABC):
    name: str

    @abstractmethod
    def format_state(self, state: TailnetState, config: Config, now: datetime) -> str:
        """Render a successfully fetched state."""

    @abstractmethod
    def format_error(self, message: str, config: Config) -> str:
        """Render an error (tailscaled unreachable, CLI missing, ...). Must never fail."""


# -------------------------------------------------------------------------- waybar


def pango_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


class WaybarFormatter(Formatter):
    """JSON for a Waybar ``custom`` module with ``"return-type": "json"``."""

    name = "waybar"

    @staticmethod
    def _dump(text: str, status: Status, tooltip: str) -> str:
        return json.dumps(
            {
                "text": text,
                "alt": status.value,
                "class": status.value,
                "tooltip": tooltip,
                "percentage": 0,
            },
            ensure_ascii=False,
        )

    @staticmethod
    def _warnings(config: Config) -> list[str]:
        return [f"⚠ Config: {pango_escape(w)}" for w in config.warnings]

    def format_state(self, state: TailnetState, config: Config, now: datetime) -> str:
        status = state.status
        text = bar_text(state, config, pango_escape)
        return self._dump(text, status, self._tooltip(state, config, now))

    def format_error(self, message: str, config: Config) -> str:
        lines = [
            f"<b>Tailscale: {STATUS_LABELS[Status.ERROR]}</b>",
            pango_escape(message),
            *self._warnings(config),
        ]
        return self._dump(config.icon("error"), Status.ERROR, "\n".join(lines))

    def _tooltip(self, state: TailnetState, config: Config, now: datetime) -> str:
        e = pango_escape
        status = state.status
        me = state.self_node
        lines = [f"<b>Tailscale: {e(STATUS_LABELS[status])}</b>"]

        for label, value in (
            ("Tailnet", clean(state.tailnet_name, 80)),
            ("Host", clean(me.hostname, 80) if me else ""),
            ("IPv4", clean(me.ipv4) if me else ""),
            ("IPv6", clean(me.ipv6) if me else ""),
        ):
            if value:
                lines.append(f"{label}: {e(value)}")

        if status is Status.NEEDS_LOGIN:
            lines.append("Please log in: <tt>tailscale login</tt>")
            lines.append(e(clean(state.auth_url) or ADMIN_URL))
        elif status is not Status.DISCONNECTED:
            exit_name = clean(state.exit_node.name, NAME_LIMIT) if state.exit_node else "none"
            lines.append(f"Exit node: {e(exit_name)}")

        if status is not Status.DISCONNECTED:  # Relay warnings are expected while stopped.
            lines.extend(f"⚠ {e(clean(h))}" for h in state.health)
        lines.extend(self._warnings(config))

        if state.peers:
            lines.append("")
            lines.append(
                f"<b>Devices ({len(state.online_devices)}/{len(state.devices)} online)</b>"
            )
            lines.append(self._peer_table(state, config, now))
        return "\n".join(lines)

    @staticmethod
    def _peer_table(state: TailnetState, config: Config, now: datetime) -> str:
        peers = [p for p in state.devices if p.online or config.show_offline_peers]
        if not peers:
            return "<i>no devices online</i>"
        # Pad on the raw text, escape afterwards, so entities don't skew widths.
        lines = align(peer_rows(peers, now))
        return "<tt>" + "\n".join(pango_escape(line) for line in lines) + "</tt>"


FORMATTERS: dict[str, type[Formatter]] = {
    WaybarFormatter.name: WaybarFormatter,
}


def get_formatter(name: str) -> Formatter:
    return FORMATTERS[name]()
