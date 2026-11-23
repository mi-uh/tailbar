"""`tailbar menu`: main menu and sub-menus in a dmenu-style launcher."""

from __future__ import annotations

from collections.abc import Callable

from tailbar import actions
from tailbar.actions import Outcome
from tailbar.config import Config
from tailbar.launcher import choose
from tailbar.model import Peer, Status, TailnetState
from tailbar.tailscale import TailscaleError, get_status
from tailbar.text import clean

NAME_LIMIT = 48

Entry = tuple[str, Callable[[], Outcome | None]]


def _marker(peer: Peer) -> str:
    return "●" if peer.online else "○"


def _name(peer: Peer) -> str:
    return clean(peer.name, NAME_LIMIT) or "?"


def _pick(config: Config, prompt: str, entries: list[Entry]) -> Outcome | None:
    """Show entries, run the chosen callback. None = cancelled."""
    index = choose(config, clean(prompt, NAME_LIMIT), [label for label, _ in entries])
    if index is None:
        return None
    return entries[index][1]()


def exit_node_menu(config: Config, state: TailnetState) -> Outcome | None:
    active = state.exit_node
    entries: list[Entry] = [
        (
            "None" + (" (active)" if active is None else ""),
            lambda: actions.set_exit_node(config, None),
        ),
    ]
    for peer in state.exit_node_options:
        label = f"{_marker(peer)} {_name(peer)}" + (" (active)" if peer.exit_node else "")
        entries.append((label, lambda p=peer: actions.set_exit_node(config, p)))
    return _pick(config, "Exit node", entries)


def _ssh_entry(config: Config, peer: Peer, dns: str) -> Entry:
    """Menu entry for SSH; the target is validated once, here."""
    try:
        target = actions.ssh_target(config, peer)
    except ValueError as exc:
        reason = str(exc).split(":", 1)[0]  # "Invalid SSH user"
        refused = Outcome(False, "SSH refused", str(exc))
        return (f"Open SSH ({reason[0].lower()}{reason[1:]})", lambda: refused)
    # User and host are shortened separately so a long user never hides the host.
    shown = f"{clean(config.ssh_user, 32)}@{dns}" if config.ssh_user else dns
    return (f"Open SSH ({shown})", lambda: actions.start_ssh(config, target))


def peer_menu(config: Config, peer: Peer) -> Outcome | None:
    entries: list[Entry] = []
    if peer.ipv4:
        entries.append(
            (
                f"Copy IPv4 ({clean(peer.ipv4)})",
                lambda: actions.copy_text(config, peer.ipv4, "IPv4"),
            )
        )
    if peer.dns_name:
        dns = clean(peer.dns_name, 80)
        entries.append(
            (
                f"Copy MagicDNS name ({dns})",
                lambda: actions.copy_text(config, peer.dns_name, "MagicDNS name"),
            )
        )
        entries.append(_ssh_entry(config, peer, dns))
    if peer.ipv4 or peer.ipv6:
        entries.append(("Ping", lambda: actions.ping(config, peer)))
    return _pick(config, _name(peer), entries)


def main_menu(config: Config, state: TailnetState) -> Outcome | None:
    exit_name = _name(state.exit_node) if state.exit_node else "none"
    entries: list[Entry] = []
    if state.status is not Status.ERROR:  # unknown backend state: nothing to toggle
        entries.append(
            (
                "Connect" if actions.wants_connect(state) else "Disconnect",
                lambda: actions.toggle_state(config, state),
            )
        )
    entries.append((f"Exit node: {exit_name}", lambda: exit_node_menu(config, state)))
    for peer in state.peers:  # already sorted: online first, then by name
        if peer.online or config.show_offline_peers:
            entries.append((f"{_marker(peer)} {_name(peer)}", lambda p=peer: peer_menu(config, p)))
    entries.append(("Open admin console", lambda: actions.open_admin_console(config)))
    return _pick(config, "Tailscale", entries)


def run(config: Config) -> Outcome | None:
    try:
        state = get_status(config.tailscale)
    except TailscaleError as exc:
        return Outcome(False, "Tailscale unreachable", str(exc))
    return main_menu(config, state)
