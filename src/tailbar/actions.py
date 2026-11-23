"""Actions that change tailscaled state. They never raise; they return an Outcome."""

from __future__ import annotations

import ipaddress
import os.path
import re
from dataclasses import dataclass

from tailbar import localapi, proc
from tailbar.config import Config
from tailbar.formatters import ADMIN_URL
from tailbar.log import debug
from tailbar.model import Peer, Status, TailnetState
from tailbar.notify import notify, signal_waybar
from tailbar.tailscale import TailscaleError, get_status
from tailbar.text import clean

NAME_LIMIT = 48

DOWN_TIMEOUT = 10.0
# Bare `tailscale up` waits until the node is Running and has no default
# timeout. Its own --timeout flag must not be used: *any* flag disables the
# "bare up only sets WantRunning" special case (cmd/tailscale/cli/up.go,
# checkForAccidentalSettingReverts, v1.104.7) and triggers the
# "requires mentioning all non-default flags" check instead.
UP_TIMEOUT = 30.0
SET_TIMEOUT = 10.0
CLIPBOARD_TIMEOUT = 5.0
# `tailscale ping`: one attempt (--c=1) with the default 5 s per-ping timeout,
# plus a 1 s sleep after a DERP pong (cmd/tailscale/cli/ping.go, v1.104.7).
PING_TIMEOUT = 15.0
# With `elevate` (pkexec) the user types a password first.
ELEVATE_TIMEOUT = 120.0

# MagicDNS FQDN: lowercase LDH labels, at least two of them.
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_MAGICDNS = re.compile(rf"{_LABEL}(?:\.{_LABEL})+")
# POSIX-ish user name; no leading "-" so ssh cannot read it as an option.
_SSH_USER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}")


@dataclass(frozen=True)
class Outcome:
    ok: bool
    title: str
    body: str = ""


def tailscale_admin(config: Config, *args: str, timeout: float) -> proc.Result:
    """Run a ``tailscale`` command that changes settings.

    Without ``elevate`` it runs as the user (operator). With ``elevate`` (e.g.
    pkexec) it runs as root after a password prompt; then the tailscale path
    must be absolute so a program earlier in the user's PATH cannot get root.
    """
    command = [*config.tailscale, *args]
    if not config.elevate:
        return proc.run(command, timeout=timeout)
    if not os.path.isabs(config.tailscale[0]):
        raise proc.CommandError(
            "With 'elevate', 'tailscale' must be an absolute path, e.g. /usr/bin/tailscale"
        )
    result = proc.run(
        [*config.elevate, *command], timeout=max(timeout, ELEVATE_TIMEOUT), check=False
    )
    if result.returncode == 0:
        return result
    tool = os.path.basename(config.elevate[0])
    # pkexec: 126 = dialog dismissed, 127 = not authorized / no polkit agent.
    if tool == "pkexec" and result.returncode == 126:
        raise proc.CommandError("Authentication cancelled")
    if tool == "pkexec" and result.returncode == 127:
        raise proc.CommandError("Not authorized (is a polkit agent running?)")
    detail = result.stderr.strip() or result.stdout.strip() or f"exit code {result.returncode}"
    raise proc.CommandError(f"{tool}: {detail}")


def connect(config: Config) -> Outcome:
    """WantRunning=true via LocalAPI; CLI ``tailscale up`` (no flags) as fallback.

    With ``elevate`` the LocalAPI is skipped: without an operator it refuses
    writes anyway, so connecting always goes through the password prompt.
    """
    if config.elevate:
        fallback_reason = "skipped because 'elevate' is set"
    else:
        try:
            localapi.set_want_running(
                True, socket_path=localapi.socket_path_from_cli(config.tailscale)
            )
        except localapi.LocalAPIError as exc:
            fallback_reason = str(exc)
        except Exception as exc:  # LocalAPI is best effort – never let it break connect
            fallback_reason = f"{type(exc).__name__}: {exc}"
        else:
            debug("connect: LocalAPI PATCH /localapi/v0/prefs ok (WantRunning=true)")
            return Outcome(True, "Tailscale connecting", "The connection is being established.")

    debug(f"connect: LocalAPI not used ({fallback_reason}) -> CLI: tailscale up")
    try:
        tailscale_admin(config, "up", timeout=UP_TIMEOUT)
    except proc.CommandTimeout as exc:
        return Outcome(
            False,
            "Tailscale: connecting takes too long",
            f"{exc}; the connection may still come up.",
        )
    except proc.CommandError as exc:
        return Outcome(
            False,
            "Tailscale: connect failed",
            f"{exc}\n(LocalAPI: {fallback_reason})",
        )
    return Outcome(True, "Tailscale connected")


def disconnect(config: Config) -> Outcome:
    try:
        tailscale_admin(config, "down", timeout=DOWN_TIMEOUT)
    except proc.CommandError as exc:
        return Outcome(False, "Tailscale: disconnect failed", str(exc))
    return Outcome(True, "Tailscale disconnected")


def wants_connect(state: TailnetState) -> bool:
    """True if the toggle action for this state is "Connect"."""
    return state.status in (Status.DISCONNECTED, Status.NEEDS_LOGIN)


def toggle(config: Config) -> Outcome:
    try:
        state = get_status(config.tailscale)
    except TailscaleError as exc:
        return Outcome(False, "Tailscale unreachable", str(exc))
    return toggle_state(config, state)


def toggle_state(config: Config, state: TailnetState) -> Outcome:
    status = state.status
    if status is Status.DISCONNECTED:
        return connect(config)
    if status in (Status.CONNECTED, Status.EXIT_NODE, Status.STARTING):
        return disconnect(config)
    if status is Status.NEEDS_LOGIN:
        # No login flow in v1 (non-goal) – just point the user to it.
        return Outcome(
            False,
            "Tailscale: login required",
            f"Run 'tailscale login' in a terminal or open {ADMIN_URL}.",
        )
    return Outcome(False, "Tailscale: unknown state", state.backend_state)


# ------------------------------------------------------------ menu actions


def _ip(peer: Peer) -> str | None:
    """The peer's Tailscale IP (IPv4 preferred), validated."""
    for candidate in (peer.ipv4, peer.ipv6):
        try:
            return str(ipaddress.ip_address(candidate))
        except ValueError:
            continue
    return None


def valid_magicdns_name(name: str) -> bool:
    return not name.startswith("-") and len(name) <= 253 and _MAGICDNS.fullmatch(name) is not None


def set_exit_node(config: Config, peer: Peer | None) -> Outcome:
    """Use ``peer`` as exit node (by IP, never by name); None clears it."""
    if peer is None:
        value, label = "", "none"
    else:
        ip = _ip(peer)
        if ip is None:
            return Outcome(False, "Exit node not set", "The device has no valid IP.")
        value, label = ip, clean(peer.name, NAME_LIMIT)
    try:
        tailscale_admin(config, "set", f"--exit-node={value}", timeout=SET_TIMEOUT)
    except proc.CommandError as exc:
        return Outcome(False, "Setting the exit node failed", str(exc))
    return Outcome(True, f"Exit node: {label}")


def copy_text(config: Config, text: str, what: str) -> Outcome:
    if not text:
        return Outcome(False, f"{what} not available")
    try:
        proc.run(config.clipboard, input=text, timeout=CLIPBOARD_TIMEOUT, detach_output=True)
    except proc.CommandError as exc:
        return Outcome(False, "Copy failed", str(exc))
    return Outcome(True, f"{what} copied", text)


# Runs inside the terminal. The target is passed as "$1", never spliced into
# the script; "--" stops ssh from reading it as an option. A missing ssh is
# detected up front, because 127 from ssh can also be the remote shell's
# status. The window stays open on 255 (connection lost or login failed) so
# the message can be read; any other status closes it as usual.
SSH_WRAPPER = (
    "if ! command -v ssh >/dev/null 2>&1; then "
    'printf "ssh not found. Press Enter to close. "; read -r _; exit 127; fi; '
    'ssh -- "$1"; status=$?; '
    'if [ "$status" -eq 255 ]; then '
    'printf "\\nssh exited with 255 (connection lost or login failed).'
    ' Press Enter to close. "; read -r _; fi; '
    'exit "$status"'
)


def ssh_target(config: Config, peer: Peer) -> str:
    """Validated ``host`` or ``user@host``; raises ValueError if unsafe.

    Without ``ssh_user``, the user comes from ~/.ssh/config.
    """
    host = peer.dns_name
    if not valid_magicdns_name(host):
        raise ValueError(f"Invalid MagicDNS name: {host!r}")
    user = config.ssh_user
    if not user:
        return host
    if not _SSH_USER.fullmatch(user):
        raise ValueError(f"Invalid SSH user: {user!r}")
    return f"{user}@{host}"


def start_ssh(config: Config, target: str) -> Outcome:
    """Open a terminal running ssh to an already validated ``target``."""
    try:
        proc.spawn([*config.terminal, "sh", "-c", SSH_WRAPPER, "tailbar-ssh", target])
    except proc.CommandExited as exc:
        # The terminal started and closed within the grace period: either the
        # terminal command is wrong or ssh ended at once (e.g. a host without
        # shell access). Only a manual ssh shows which.
        return Outcome(
            False,
            "SSH ended immediately",
            f"{exc}\nRun 'ssh {target}' in a terminal to see why.",
        )
    except proc.CommandError as exc:
        return Outcome(False, "SSH terminal failed", str(exc))
    return Outcome(True, "SSH opened", target)


def open_ssh(config: Config, peer: Peer) -> Outcome:
    try:
        target = ssh_target(config, peer)
    except ValueError as exc:
        return Outcome(False, "SSH refused", str(exc))
    return start_ssh(config, target)


def ping(config: Config, peer: Peer) -> Outcome:
    ip = _ip(peer)
    if ip is None:
        return Outcome(False, "Ping not possible", "The device has no valid IP.")
    try:
        # --until-direct=false: otherwise a single pong via DERP ends with
        # "direct connection not established" (ping.go, v1.104.7).
        result = proc.run(
            [*config.tailscale, "ping", "--c=1", "--until-direct=false", ip],
            timeout=PING_TIMEOUT,
        )
    except proc.CommandError as exc:
        return Outcome(False, f"Ping {clean(peer.name, NAME_LIMIT)} failed", str(exc))
    lines = result.stdout.strip().splitlines()
    return Outcome(True, f"Ping {clean(peer.name, NAME_LIMIT)}", lines[-1] if lines else "")


def open_admin_console(config: Config) -> Outcome:
    try:
        proc.spawn(["xdg-open", ADMIN_URL])
    except proc.CommandError as exc:
        return Outcome(False, "Admin console not opened", str(exc))
    return Outcome(True, "Admin console opened", ADMIN_URL)


def report(config: Config, outcome: Outcome) -> int:
    """Notify about the outcome, refresh Waybar, return the exit code."""
    notify(config, outcome.title, outcome.body, error=not outcome.ok)
    signal_waybar(config)
    return 0 if outcome.ok else 1
