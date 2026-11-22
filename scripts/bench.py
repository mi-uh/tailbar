#!/usr/bin/env python3
"""Measure the wall-clock time of `tailbar status` (informational, no pass/fail).

Runs the real entry point as a subprocess against a fake `tailscale` that just
prints a fixture, so no tailscaled is needed. The fake binary and config live
in a temporary directory; the user's config is not touched.

    python3 scripts/bench.py [--runs N] [--fixture NAME] [--tailbar PATH]
"""

from __future__ import annotations

import argparse
import os
import shlex
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--fixture", default="exit_node")
    parser.add_argument("--tailbar", default=str(ROOT / "tailbar"))
    args = parser.parse_args()

    fixture = ROOT / "tests" / "fixtures" / f"{args.fixture}.json"
    if not fixture.is_file():
        sys.exit(f"Fixture not found: {fixture}")

    with tempfile.TemporaryDirectory(prefix="tailbar-bench-") as tmp:
        fake = Path(tmp) / "tailscale"
        fake.write_text(f"#!/bin/sh\nexec cat {shlex.quote(str(fixture))}\n")
        fake.chmod(0o755)
        conf = Path(tmp) / "tailbar" / "config.toml"
        conf.parent.mkdir()
        conf.write_text(f"tailscale = [{str(fake)!r}]\n".replace("'", '"'))
        env = {**os.environ, "XDG_CONFIG_HOME": tmp}

        def timed(cmd: list[str]) -> list[float]:
            subprocess.run(cmd, env=env, capture_output=True, check=True)  # warm-up
            samples = []
            for _ in range(args.runs):
                start = time.perf_counter()
                subprocess.run(cmd, env=env, capture_output=True, check=True)
                samples.append((time.perf_counter() - start) * 1000)
            return samples

        rows = [
            ("python3 -c pass (Baseline)", timed([sys.executable, "-c", "pass"])),
            ("fake tailscale (Baseline)", timed([str(fake)])),
            (f"{args.tailbar} status", timed([args.tailbar, "status"])),
        ]

    print(f"{args.runs} runs, fixture {args.fixture!r}, target for status: < 200 ms\n")
    for label, s in rows:
        print(
            f"  {label:<40} median {statistics.median(s):6.1f} ms"
            f"   min {min(s):6.1f}   max {max(s):6.1f}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
