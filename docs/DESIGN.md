# Design decisions

Why tailbar is built the way it is. For usage see the [README](../README.md).

## Layers

| Module | Role |
|---|---|
| `tailscale.py` | Data source: runs `tailscale status --json` |
| `model.py` | Parses that JSON into `TailnetState` / `Peer` – the only module that knows the Tailscale JSON layout |
| `formatters.py` | Turns the model into bar output; `Formatter` base class + `FORMATTERS` registry |
| `actions.py`, `menu.py`, `launcher.py` | Toggle, exit node, copy, SSH, ping; launcher menus |
| `proc.py` | The only place that spawns programs |

**Why:** another bar (i3blocks, polybar, plain) only needs a new `Formatter`
subclass; another data source (e.g. LocalAPI status) only needs to produce a
`TailnetState`.

## Robustness rules

- `tailbar status` always prints exactly one valid JSON line; any failure becomes
  `class: error` with the message in the tooltip. Waybar must never show an
  empty module or a traceback.
- Invalid config entries fall back to their default and are reported as a
  warning (tooltip, stderr) instead of aborting.
- Every subprocess: argument list, `shell=False`, timeout.

## Connect: LocalAPI first, CLI fallback

`tailscale up` with *any* flag (even `--timeout`) runs the "requires
mentioning all non-default flags" check and can fail on customised nodes. A
bare `tailscale up` is safe, but blocks until the node is Running.

tailbar therefore sets `WantRunning` via `PATCH /localapi/v0/prefs` on the
Unix socket. The LocalAPI is **not a stable public API**: any failure or
unexpected answer (socket missing, non-200, non-JSON, `WantRunning` not
applied) falls back to a bare `tailscale up`, bounded by a subprocess timeout.
`TAILBAR_DEBUG=1` shows which path was used.

Disconnect uses `tailscale down`; the exit node is set with
`tailscale set --exit-node=<ip>`.

With `elevate` (e.g. pkexec) these commands run as root after a password
prompt and the LocalAPI is skipped. The tailscale path must then be absolute,
so no program earlier in the user's PATH can be run as root.

Sources (tailscale/tailscale, tag v1.104.7, commit `cbc74fe4`): listed in the
docstring of `src/tailbar/localapi.py`; `ping` flags in `actions.py`.

## Launcher selection by index

Peer names can be duplicated or chosen by whoever controls a node, so the
selection is never matched by its displayed text:

- fuzzel `--index`, rofi `-format i` return the index directly.
- wofi and other launchers get numbered lines; the returned line must equal
  the line sent with that number, otherwise it counts as cancelled.

## Untrusted names

- Names, OS and tailnet are cleaned before display (control characters, line
  breaks, bidi overrides, zero-width characters) and truncated. A line break in
  a hostname would otherwise shift launcher indices or break the tooltip table.
- Tooltip and bar text are Pango-escaped after cleaning (and padding).
- SSH: MagicDNS name and SSH user are validated; a leading `-` is rejected.
  The target is passed to a fixed `sh -c 'ssh -- "$1" …'` script as an
  argument, never spliced into it. No user by default, because tailbar cannot
  know user and key per device (see README, SSH).
- The exit node is set by IP, never by name.

## Startup time (`status` < 200 ms)

Waybar runs `status` every few seconds.

- **Fast path:** plain `status` / `status --format waybar` skip argparse, which
  costs ~50 ms on Python 3.14 (it imports `shutil` and `_colorize`). A test
  asserts identical output to the argparse path.
- `os.path` instead of `pathlib`; `tempfile` and the action modules are
  imported lazily.
- Measure with `make bench`.

## Install layout

`install.sh` (also used by `make install`) copies the package to
`$PREFIX/lib/tailbar/`, pre-compiles it and installs the entry script as
`$PREFIX/bin/tailbar` (default `PREFIX=~/.local`; no root, no RPM and no `make`
needed on Fedora Atomic). A single-file zipapp was dropped:
Python cannot cache bytecode inside a zip, which cost ~35 ms per call.

## Programs that outlive the call

- `wl-copy` / `xclip` fork a child that keeps inherited pipes open; their output
  goes to `/dev/null` / a temp file so tailbar does not wait for the child.
- Terminal (SSH) and `xdg-open` are started detached; failures within the first
  0.5 s are still reported.
