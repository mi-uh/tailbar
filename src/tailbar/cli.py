"""Command line interface."""

from __future__ import annotations

import argparse
import contextlib
import sys
from datetime import UTC, datetime

from tailbar import __version__
from tailbar import config as config_mod
from tailbar.formatters import FORMATTERS, get_formatter
from tailbar.tailscale import TailscaleError, get_status


def cmd_status(args: argparse.Namespace) -> int:
    """Print the bar status. Always prints exactly one valid record, never a traceback."""
    formatter = get_formatter(args.format)
    cfg = _load_config()
    try:
        state = get_status(cfg.tailscale)
        output = formatter.format_state(state, cfg, datetime.now(UTC))
    except TailscaleError as exc:
        output = formatter.format_error(str(exc), cfg)
    except Exception as exc:  # last line of defence for the bar
        output = formatter.format_error(f"Internal error: {type(exc).__name__}: {exc}", cfg)
    print(output, flush=True)
    return 0


def _load_config() -> config_mod.Config:
    try:
        return config_mod.load()
    except Exception as exc:  # defensive: config.load already handles expected errors
        return config_mod.Config(warnings=[f"Config could not be loaded: {exc}"])


def _run_action(action) -> int:
    """Run an action with notification + Waybar signal; never a traceback.

    An action returning None was cancelled by the user (Escape in the
    launcher): exit quietly without notification.
    """
    from tailbar import actions, log  # not needed by the status fast path

    cfg = _load_config()
    for warning in cfg.warnings:
        log.stderr(f"Config: {warning}")
    try:
        outcome = action(cfg)
    except Exception as exc:
        outcome = actions.Outcome(False, "tailbar: internal error", f"{type(exc).__name__}: {exc}")
    if outcome is None:
        return 0
    try:
        return actions.report(cfg, outcome)
    except Exception as exc:
        log.stderr(f"{outcome.title}: {outcome.body} ({type(exc).__name__}: {exc})")
        return 1


def cmd_toggle(args: argparse.Namespace) -> int:
    from tailbar.actions import toggle

    return _run_action(toggle)


def cmd_menu(args: argparse.Namespace) -> int:
    from tailbar import menu

    return _run_action(menu.run)


def cmd_peers(args: argparse.Namespace) -> int:
    """Readable peer table for the terminal (debugging aid)."""
    from tailbar import log
    from tailbar.formatters import STATUS_LABELS, align, peer_rows
    from tailbar.text import clean

    cfg = _load_config()
    try:
        state = get_status(cfg.tailscale)
    except TailscaleError as exc:
        log.stderr(str(exc))
        return 1
    me = state.self_node
    print(f"Status:    {STATUS_LABELS[state.status]} ({clean(state.backend_state)})")
    if state.tailnet_name:
        print(f"Tailnet:   {clean(state.tailnet_name)}")
    if me:
        ips = " ".join(ip for ip in (me.ipv4, me.ipv6) if ip)
        print(f"Host:      {clean(me.hostname)}  {ips}".rstrip())
    print(f"Exit node: {clean(state.exit_node.name) if state.exit_node else 'none'}")
    print(f"Devices:   {len(state.online_devices)}/{len(state.devices)} online")
    if state.devices:
        print()
        header = ("", "NAME", "OS", "IPV4", "CONNECTION")
        for line in align([header, *peer_rows(state.devices, datetime.now(UTC))]):
            print(line)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tailbar", description="Tailscale for Waybar")
    parser.add_argument("--version", action="version", version=f"tailbar {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p_status = sub.add_parser("status", help="Print the status for the bar")
    p_status.add_argument("--format", choices=sorted(FORMATTERS), default="waybar")
    p_status.set_defaults(func=cmd_status)

    p_toggle = sub.add_parser("toggle", help="Connect or disconnect")
    p_toggle.set_defaults(func=cmd_toggle)

    p_menu = sub.add_parser("menu", help="Open the menu in the launcher")
    p_menu.set_defaults(func=cmd_menu)

    p_peers = sub.add_parser("peers", help="Print a device table (debugging)")
    p_peers.set_defaults(func=cmd_peers)
    return parser


def main(argv: list[str] | None = None) -> int:
    # Waybar may start us with a non-UTF-8 locale; icons must still be printable.
    if hasattr(sys.stdout, "reconfigure"):
        with contextlib.suppress(ValueError, OSError):
            sys.stdout.reconfigure(encoding="utf-8")
    argv = sys.argv[1:] if argv is None else argv
    # Fast path: Waybar runs `status` every few seconds. Building the argparse
    # parser costs ~50 ms on Python 3.14 (it imports shutil/_colorize), so the
    # plain status invocations skip it. Everything else goes through argparse.
    fast = _FAST_STATUS.get(tuple(argv))
    if fast is not None:
        return cmd_status(argparse.Namespace(command="status", format=fast))
    args = build_parser().parse_args(argv)
    return args.func(args)


_FAST_STATUS: dict[tuple[str, ...], str] = {
    ("status",): "waybar",
    **{("status", "--format", name): name for name in FORMATTERS},
    **{("status", f"--format={name}"): name for name in FORMATTERS},
}
