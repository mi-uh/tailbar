"""Data model for the tailnet state.

This is the only module that knows the JSON layout of ``tailscale status --json``
(ipnstate.Status). Everything else works with :class:`TailnetState` and :class:`Peer`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class ParseError(ValueError):
    """The status JSON does not have the expected structure."""


class Status(StrEnum):
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    NEEDS_LOGIN = "needs-login"
    STARTING = "starting"
    EXIT_NODE = "exit-node"
    ERROR = "error"


# BackendState -> Status (exit-node is derived from CONNECTED + active exit node).
_BACKEND_STATES: dict[str, Status] = {
    "Running": Status.CONNECTED,
    "Stopped": Status.DISCONNECTED,  # WantRunning = false
    "NeedsLogin": Status.NEEDS_LOGIN,
    "NeedsMachineAuth": Status.NEEDS_LOGIN,
    "Starting": Status.STARTING,
    "NoState": Status.STARTING,
}


@dataclass(frozen=True)
class Peer:
    id: str
    name: str  # short name: first label of the MagicDNS name, else HostName
    hostname: str
    dns_name: str  # MagicDNS FQDN without trailing dot ("" if unknown)
    os: str
    ipv4: str
    ipv6: str
    online: bool
    cur_addr: str
    relay: str
    last_seen: datetime | None
    exit_node: bool
    exit_node_option: bool
    is_self: bool = False

    @property
    def direct(self) -> bool:
        return bool(self.cur_addr)

    @property
    def sort_key(self) -> tuple[bool, str, str]:
        """Online first, then alphabetically (case-insensitive)."""
        return (not self.online, self.name.casefold(), self.id)


@dataclass(frozen=True)
class TailnetState:
    backend_state: str
    tailnet_name: str
    magic_dns_suffix: str
    self_node: Peer | None
    peers: tuple[Peer, ...]
    exit_node: Peer | None
    auth_url: str = ""
    health: tuple[str, ...] = field(default_factory=tuple)

    @property
    def status(self) -> Status:
        base = _BACKEND_STATES.get(self.backend_state, Status.ERROR)
        if base is Status.CONNECTED and self.exit_node is not None:
            return Status.EXIT_NODE
        return base

    @property
    def is_running(self) -> bool:
        return self.backend_state == "Running"

    @property
    def devices(self) -> tuple[Peer, ...]:
        """All tailnet devices: this device first (once registered), then the peers."""
        me = self.self_node
        if me is not None and (me.ipv4 or me.ipv6):
            return (me, *self.peers)
        return self.peers

    @property
    def online_devices(self) -> tuple[Peer, ...]:
        return tuple(p for p in self.devices if p.online)

    @property
    def exit_node_options(self) -> tuple[Peer, ...]:
        return tuple(p for p in self.peers if p.exit_node_option)


# --------------------------------------------------------------------------- parsing

_FRACTION = re.compile(r"\.(\d+)")


def parse_time(value: Any) -> datetime | None:
    """Parse Go's RFC 3339 timestamps; the zero time means "never"."""
    if not isinstance(value, str) or not value or value.startswith("0001-01-01"):
        return None
    # Go emits up to nanoseconds; Python < 3.12 only accepts microseconds.
    text = _FRACTION.sub(lambda m: "." + m.group(1)[:6].ljust(6, "0"), value, count=1)
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _str(d: dict[str, Any], key: str) -> str:
    value = d.get(key)
    return value if isinstance(value, str) else ""


def _ips(value: Any) -> tuple[str, str]:
    """First IPv4 and first IPv6 address (prefix lengths stripped)."""
    ipv4 = ipv6 = ""
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, str):
            continue
        ip = item.split("/", 1)[0]
        if ":" in ip:
            ipv6 = ipv6 or ip
        elif ip:
            ipv4 = ipv4 or ip
    return ipv4, ipv6


def parse_peer(d: Any) -> Peer:
    if not isinstance(d, dict):
        raise ParseError("Peer entry is not an object")
    hostname = _str(d, "HostName")
    dns_name = _str(d, "DNSName").rstrip(".")
    short = dns_name.split(".", 1)[0] if dns_name else ""
    ipv4, ipv6 = _ips(d.get("TailscaleIPs"))
    return Peer(
        id=_str(d, "ID") or _str(d, "PublicKey"),
        name=short or hostname or ipv4 or "?",
        hostname=hostname,
        dns_name=dns_name,
        os=_str(d, "OS"),
        ipv4=ipv4,
        ipv6=ipv6,
        online=d.get("Online") is True,
        cur_addr=_str(d, "CurAddr"),
        relay=_str(d, "Relay"),
        last_seen=parse_time(d.get("LastSeen")),
        exit_node=d.get("ExitNode") is True,
        exit_node_option=d.get("ExitNodeOption") is True,
    )


def _find_exit_node(data: dict[str, Any], peers: tuple[Peer, ...]) -> Peer | None:
    active = next((p for p in peers if p.exit_node), None)
    if active is not None:
        return active
    status = data.get("ExitNodeStatus")
    if not isinstance(status, dict):
        return None
    node_id = _str(status, "ID")
    match = next((p for p in peers if node_id and p.id == node_id), None)
    if match is not None:
        return match
    # Exit node not in the peer list (should not happen) – build a placeholder.
    ipv4, ipv6 = _ips(status.get("TailscaleIPs"))
    return Peer(
        id=node_id,
        name=ipv4 or node_id or "?",
        hostname="",
        dns_name="",
        os="",
        ipv4=ipv4,
        ipv6=ipv6,
        online=status.get("Online") is True,
        cur_addr="",
        relay="",
        last_seen=None,
        exit_node=True,
        exit_node_option=True,
    )


def parse_status(data: Any) -> TailnetState:
    """Convert the decoded ``tailscale status --json`` output into a TailnetState."""
    if not isinstance(data, dict):
        raise ParseError("Status JSON is not an object")
    backend_state = _str(data, "BackendState")
    if not backend_state:
        raise ParseError("Status JSON has no BackendState")

    raw_self = data.get("Self")
    self_node = replace(parse_peer(raw_self), is_self=True) if isinstance(raw_self, dict) else None

    raw_peers = data.get("Peer")
    if raw_peers is None:
        raw_peers = {}
    if not isinstance(raw_peers, dict):
        raise ParseError("'Peer' is not an object")
    peers = tuple(
        sorted(
            (
                parse_peer(p)
                for p in raw_peers.values()
                # Nodes of users this node was shared with; `tailscale status` hides them too.
                if not (isinstance(p, dict) and p.get("ShareeNode") is True)
            ),
            key=lambda p: p.sort_key,
        )
    )

    tailnet = data.get("CurrentTailnet")
    tailnet = tailnet if isinstance(tailnet, dict) else {}
    health = data.get("Health")
    health = tuple(h for h in health if isinstance(h, str)) if isinstance(health, list) else ()

    return TailnetState(
        backend_state=backend_state,
        tailnet_name=_str(tailnet, "Name"),
        magic_dns_suffix=_str(tailnet, "MagicDNSSuffix") or _str(data, "MagicDNSSuffix"),
        self_node=self_node,
        peers=peers,
        exit_node=_find_exit_node(data, peers),
        auth_url=_str(data, "AuthURL"),
        health=health,
    )
