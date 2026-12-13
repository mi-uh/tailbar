#!/usr/bin/env python3
"""Set up a demo tailbar config with fake Tailscale data (for screenshots).

Creates a directory with a fake `tailscale` that prints a fixture from
tests/fixtures/ and a tailbar config using it. "Last seen" times are shifted
relative to now. Actions (connect, exit node, ping) only print to stderr; the
LocalAPI points to a non-existent socket. The user's config is not touched.

    python3 scripts/demo.py [--fixture NAME] [--dir PATH]
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Offline peers by HostName -> how long ago they were last seen.
LAST_SEEN = {"nas": timedelta(days=3), "Workstation": timedelta(hours=9)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fixture", default="exit_node")
    parser.add_argument("--dir", default=os.path.join(tempfile.gettempdir(), "tailbar-demo"))
    args = parser.parse_args()

    fixture = ROOT / "tests" / "fixtures" / f"{args.fixture}.json"
    if not fixture.is_file():
        sys.exit(f"Fixture not found: {fixture}")

    demo = Path(args.dir)
    (demo / "tailbar").mkdir(parents=True, exist_ok=True)

    status = json.loads(fixture.read_text())
    now = datetime.now(UTC)
    for peer in (status.get("Peer") or {}).values():
        ago = LAST_SEEN.get(peer.get("HostName"))
        if ago and not peer.get("Online"):
            peer["LastSeen"] = (now - ago).strftime("%Y-%m-%dT%H:%M:%SZ")
    status_file = demo / "status.json"
    status_file.write_text(json.dumps(status, indent=2))

    fake = demo / "tailscale"
    fake.write_text(
        "#!/bin/sh\n"
        'case " $* " in\n'
        f"  *' status '*) exec cat {shlex.quote(str(status_file))} ;;\n"
        "esac\n"
        'echo "demo tailscale: $*" >&2\n'
    )
    fake.chmod(0o755)

    config = [
        f"tailscale = {json.dumps([str(fake), '--socket=' + str(demo / 'no-socket')])}",
    ]
    # Keep the user's fuzzel theme although XDG_CONFIG_HOME points to the demo.
    fuzzel_ini = Path.home() / ".config" / "fuzzel" / "fuzzel.ini"
    if fuzzel_ini.is_file():
        launcher = ["fuzzel", "--dmenu", f"--config={fuzzel_ini}"]
        config.append(f"launcher = {json.dumps(launcher)}")
    (demo / "tailbar" / "config.toml").write_text("\n".join(config) + "\n")

    env = f"XDG_CONFIG_HOME={shlex.quote(str(demo))}"
    print(f"Demo set up in {demo} (fixture {args.fixture!r})\n")
    print(f"  {env} {ROOT / 'tailbar'} status")
    print(f"  {env} {ROOT / 'tailbar'} menu")
    print("\nWaybar module (temporarily):")
    print(f'  "exec": "env {env} ~/.local/bin/tailbar status",')
    print(f'  "on-click": "env {env} ~/.local/bin/tailbar menu",')
    return 0


if __name__ == "__main__":
    sys.exit(main())
