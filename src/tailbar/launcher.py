"""dmenu-style launchers (fuzzel, rofi, wofi, ...).

The selection is always returned as an index into the item list – never by
matching the displayed text, which may be ambiguous (equal peer names) or
attacker-influenced (peer hostnames).

- fuzzel: ``--index`` prints the 0-based index of the selected entry.
- rofi: ``-format i`` prints the 0-based index.
- wofi and any other launcher: each line gets a unique number prefix
  (``1  Connect``). The returned line must be *exactly* the line we sent at
  that number, otherwise it is treated as cancelled (free text input).
"""

from __future__ import annotations

import os.path
import re

from tailbar import proc
from tailbar.config import Config
from tailbar.log import debug

TIMEOUT = 300.0  # the user is choosing; generous but bounded
_NUMBERED = re.compile(r"\s*(\d+) ")


def kind(launcher: list[str]) -> str:
    name = os.path.basename(launcher[0]) if launcher else ""
    return name if name in ("fuzzel", "rofi", "wofi") else "generic"


def _numbered(items: list[str]) -> list[str]:
    width = len(str(len(items)))
    return [f"{i + 1:>{width}}  {item}" for i, item in enumerate(items)]


def choose(config: Config, prompt: str, items: list[str]) -> int | None:
    """Show ``items`` and return the chosen index, or None if cancelled.

    Items must not contain newlines (see :func:`tailbar.text.clean`).
    Raises :class:`proc.CommandError` if the launcher cannot be started.
    """
    if not items:
        return None
    if any("\n" in item or "\r" in item for item in items):
        raise ValueError("launcher items must be single lines")

    args = list(config.launcher)
    launcher = kind(args)
    lines = items
    if launcher == "fuzzel":
        if "--index" not in args:
            args.append("--index")
        args.append(f"--prompt={prompt}: ")
    elif launcher == "rofi":
        # Our parsing needs "-format i"; drop a user-supplied -format value.
        while "-format" in args:
            i = args.index("-format")
            del args[i : i + 2]
        args += ["-format", "i", "-p", prompt]
    else:
        lines = _numbered(items)
        if launcher == "wofi":
            args.append(f"--prompt={prompt}")

    try:
        result = proc.run(args, input="\n".join(lines) + "\n", timeout=TIMEOUT, check=False)
    except proc.CommandTimeout:
        debug(f"launcher left open for {TIMEOUT:g} s: treated as cancelled")
        return None
    if result.returncode != 0:
        # Escape/abort. Launchers also use non-zero codes for real errors, but
        # cannot be told apart reliably – log it for debugging.
        debug(f"launcher exit {result.returncode}: {result.stderr.strip()}")
        return None
    output = result.stdout.rstrip("\r\n")

    if launcher in ("fuzzel", "rofi"):
        try:
            index = int(output.strip())
        except ValueError:
            return None
        return index if 0 <= index < len(items) else None

    match = _NUMBERED.match(output)
    if not match:
        return None
    index = int(match.group(1)) - 1
    if 0 <= index < len(lines) and lines[index] == output:
        return index
    return None
