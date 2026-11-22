"""stderr output and the TAILBAR_DEBUG switch.

Set ``TAILBAR_DEBUG=1`` to log every spawned command and whether ``connect``
used the LocalAPI or the CLI fallback. Debug output goes to stderr only, so
``tailbar status`` stdout stays valid JSON.
"""

from __future__ import annotations

import os
import sys


def debug_enabled() -> bool:
    return os.environ.get("TAILBAR_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}


def stderr(message: str) -> None:
    print(f"tailbar: {message}", file=sys.stderr, flush=True)


def debug(message: str) -> None:
    if debug_enabled():
        print(f"tailbar[debug]: {message}", file=sys.stderr, flush=True)
