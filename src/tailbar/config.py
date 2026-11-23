"""Configuration from ``$XDG_CONFIG_HOME/tailbar/config.toml``.

All keys are optional. Invalid or unknown entries never abort the program:
they fall back to the default and are reported in :attr:`Config.warnings`.
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from typing import Any

DEFAULT_ICONS: dict[str, str] = {
    # Plain Unicode symbols present in common fonts (DejaVu, Noto), no Nerd Font
    # needed. Text presentation only: no characters that render as color emoji.
    "connected": "◉",
    "disconnected": "○",
    "exit_node": "⇄",
    "error": "✕",
}
# Optional keys that fall back to the "disconnected" icon.
ICON_KEYS = frozenset({*DEFAULT_ICONS, "needs_login", "starting"})


@dataclass
class Config:
    launcher: list[str] = field(default_factory=lambda: ["fuzzel", "--dmenu"])
    clipboard: list[str] = field(default_factory=lambda: ["wl-copy"])
    terminal: list[str] = field(default_factory=lambda: ["foot", "-e"])
    tailscale: list[str] = field(default_factory=lambda: ["tailscale"])
    notify: list[str] = field(default_factory=lambda: ["notify-send"])
    # Prefix for commands that change Tailscale settings, e.g. ["pkexec"].
    # Empty: rely on `tailscale set --operator=$USER` (no password prompt).
    elevate: list[str] = field(default_factory=list)
    ssh_user: str = ""
    signal: int = 8
    show_offline_peers: bool = True
    icons: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_ICONS))
    warnings: list[str] = field(default_factory=list)

    def icon(self, key: str) -> str:
        """Icon for ``key``; unknown keys fall back to the disconnected icon."""
        return self.icons.get(key) or self.icons.get("disconnected", "")


def config_path(env: dict[str, str] | None = None) -> str:
    # os.path rather than pathlib: pathlib costs ~30 ms of startup per `status` call.
    env = os.environ if env is None else env
    base = env.get("XDG_CONFIG_HOME") or ""
    if not os.path.isabs(base):
        base = os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "tailbar", "config.toml")


def _is_str_list(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(v, str) and v for v in value)


_LIST_KEYS = ("launcher", "clipboard", "terminal", "tailscale", "notify")
_VAR = re.compile(r"\$(\w+|\{\w+\})")


def expand_arg(arg: str, env: dict[str, str] | None = None) -> tuple[str, list[str]]:
    """Expand ``~`` and ``$VAR`` / ``${VAR}`` in one command argument.

    tailbar never uses a shell, so this replaces the expansion a shell would do
    for the user's own config. ``~`` is expanded at the start of the argument
    and after ``--option=``. Unset variables are kept as written and returned
    as the second element so they can be reported.
    """
    env = os.environ if env is None else env
    prefix, value = "", arg
    if arg.startswith("-") and "=" in arg:
        prefix, value = arg.split("=", 1)
        prefix += "="
    if value == "~" or value.startswith("~/"):
        home = env.get("HOME") or os.path.expanduser("~")
        value = home + value[1:]

    missing: list[str] = []

    def replace(match: re.Match[str]) -> str:
        name = match.group(1).strip("{}")
        if name in env:
            return env[name]
        missing.append(name)
        return match.group(0)

    return prefix + _VAR.sub(replace, value), missing


def from_dict(data: dict[str, Any]) -> Config:
    cfg = Config()
    warn = cfg.warnings.append

    for key, value in data.items():
        if key == "elevate" and value == []:
            cfg.elevate = []
        elif key in (*_LIST_KEYS, "elevate"):
            if _is_str_list(value):
                expanded = []
                for arg in value:
                    new, missing = expand_arg(arg)
                    expanded.append(new)
                    warn_missing = (f"'{key}': variable ${name} is not set" for name in missing)
                    cfg.warnings.extend(warn_missing)
                setattr(cfg, key, expanded)
            else:
                kind = "a list" if key == "elevate" else "a non-empty list"
                warn(f"'{key}' must be {kind} of strings")
        elif key == "ssh_user":
            if isinstance(value, str):
                cfg.ssh_user = value
            else:
                warn("'ssh_user' must be a string")
        elif key == "signal":
            # bool is a subclass of int – reject it explicitly.
            if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 30:
                cfg.signal = value
            else:
                warn("'signal' must be an integer between 1 and 30")
        elif key == "show_offline_peers":
            if isinstance(value, bool):
                cfg.show_offline_peers = value
            else:
                warn("'show_offline_peers' must be true or false")
        elif key == "icons":
            if isinstance(value, dict):
                for name, icon in value.items():
                    if name not in ICON_KEYS:
                        warn(f"Unknown icon '{name}'")
                    elif isinstance(icon, str):
                        cfg.icons[name] = icon
                    else:
                        warn(f"'icons.{name}' must be a string")
            else:
                warn("'icons' must be a table")
        else:
            warn(f"Unknown option '{key}'")
    return cfg


def load(path: str | os.PathLike[str] | None = None) -> Config:
    path = config_path() if path is None else os.fspath(path)
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except FileNotFoundError:
        return Config()
    except (OSError, tomllib.TOMLDecodeError) as exc:
        cfg = Config()
        cfg.warnings.append(f"Cannot read config {path}: {exc}")
        return cfg
    return from_dict(data)
