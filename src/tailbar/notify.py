"""User feedback: desktop notifications and the Waybar refresh signal."""

from __future__ import annotations

from tailbar import proc
from tailbar.config import Config
from tailbar.log import stderr

NOTIFY_TIMEOUT = 5.0
SIGNAL_TIMEOUT = 2.0


def _escape_body(text: str) -> str:
    # The notification spec allows markup in the body (mako/dunst render it),
    # so stray "<" or "&" from stderr must be escaped.
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def notify(config: Config, title: str, body: str = "", *, error: bool = False) -> None:
    """Show a notification; falls back to stderr only if that is impossible."""
    stderr(f"{title}: {body}" if body else title)
    args = [
        *config.notify,
        "--app-name=tailbar",
        f"--urgency={'critical' if error else 'normal'}",
        title,
    ]
    if body:
        args.append(_escape_body(body))
    try:
        proc.run(args, timeout=NOTIFY_TIMEOUT)
    except proc.CommandError as exc:
        stderr(f"Notification failed ({exc})")


def signal_waybar(config: Config) -> None:
    """Ask Waybar to re-run the module (``pkill -x -RTMIN+<n> waybar``)."""
    try:
        # -x: match the process name exactly. Without it the pattern also hits
        # helpers like "waybar-mpris", and the default action of a real-time
        # signal without a handler is to terminate the process.
        # pkill exits 1 if no waybar is running – not an error for us.
        result = proc.run(
            ["pkill", "-x", f"-RTMIN+{config.signal}", "waybar"],
            timeout=SIGNAL_TIMEOUT,
            check=False,
        )
    except proc.CommandError as exc:
        stderr(f"Waybar signal failed ({exc})")
        return
    if result.returncode > 1:
        stderr(f"Waybar signal failed: {result.stderr.strip() or result.returncode}")
