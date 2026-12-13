# tailbar

Waybar module and launcher menu for [Tailscale](https://tailscale.com) on Wayland.

> tailbar is an independent project and is not affiliated with or endorsed by Tailscale Inc.

<p align="center">
  <img src="docs/screenshot-tooltip.png" alt="Tooltip" width="380">
  <img src="docs/screenshot-menu.png" alt="Menu" width="300">
</p>
<p align="center"><sub>Screenshots use the demo data from <code>tests/fixtures/</code>.</sub></p>

## Features

- **Bar:** connection state, number of online devices, active exit node.
- **Tooltip:** tailnet, own host and IPs, all devices (online first) with OS,
  IPv4 and connection type (`direct` / `relay <region>`) or last seen.
- **Menu (left or right click):** connect / disconnect, choose exit node, per
  device copy IPv4 or MagicDNS name, open SSH, ping; open the admin console.

**Note:** disconnecting or changing the exit node interrupts Tailscale
connections, including an SSH session that runs over Tailscale.

## Supported environments

| | |
|---|---|
| **Tested** | Fedora 45 Sway Atomic with Waybar |
| **Should work** | Any Wayland compositor with Waybar (Hyprland, niri, River, Wayfire, labwc, …) |
| **Not supported** | GNOME (no layer shell, no Waybar), X11 window managers |

## Requirements

- Python ≥ 3.11 (standard library only)
- `tailscale` CLI with a running `tailscaled`
- Launcher in dmenu mode: `fuzzel` (default), `rofi` or `wofi`
- `wl-copy` (wl-clipboard), `notify-send` with a notification daemon (mako, dunst, …),
  `foot` (or another terminal), `xdg-open`

## Installation

Run on the host as your user from the repository root (no root, no RPM –
works on Fedora Atomic):

```sh
./install.sh              # ~/.local/bin/tailbar + ~/.local/lib/tailbar/
./install.sh uninstall
```

`PREFIX=/other/prefix ./install.sh` changes the location. `make install` /
`make uninstall` do the same. Run it again after updating the repository.

## Permissions

Connecting, disconnecting and setting an exit node change Tailscale settings.
Choose one way:

**Operator (recommended):** allow your user once (needs root), no prompts later:

```sh
sudo tailscale set --operator=$USER
```

Any program running as your user can then change Tailscale settings.

**Password prompt:** no operator; each change asks for your password via polkit.
Needs a running polkit agent. In `~/.config/tailbar/config.toml`:

```toml
elevate = ["pkexec"]
tailscale = ["/usr/bin/tailscale"]   # absolute path required
```

## Waybar

1. Add the module from [examples/waybar-config.jsonc](examples/waybar-config.jsonc)
   to your Waybar config and list `"custom/tailbar"` in a `modules-*` array.
2. Optional: append [examples/style.css](examples/style.css) to your Waybar
   `style.css` for per-state colors.
3. Reload Waybar: `pkill -x -SIGUSR2 waybar` (or restart it).

The module sets one of these CSS classes:

| Class | Meaning |
|---|---|
| `connected` | Connected |
| `exit-node` | Connected, exit node active (name shown in the bar) |
| `disconnected` | Stopped (`tailscale down`) |
| `starting` | tailscaled is starting |
| `needs-login` | Login required – run `tailscale login`; tailbar has no login flow |
| `error` | tailscaled unreachable or CLI missing; details in the tooltip |

The device count is only shown while connected.

## Configuration

Optional: `~/.config/tailbar/config.toml` (respects `$XDG_CONFIG_HOME`).
[examples/config.toml](examples/config.toml) lists every option with its default:

| Option | Default | Purpose |
|---|---|---|
| `launcher` | `["fuzzel", "--dmenu"]` | Menu launcher |
| `clipboard` | `["wl-copy"]` | Clipboard command (text on stdin) |
| `terminal` | `["foot", "-e"]` | Terminal for [SSH](#ssh) |
| `tailscale` | `["tailscale"]` | Tailscale CLI; a `--socket` flag is also used for the LocalAPI |
| `notify` | `["notify-send"]` | Notification command |
| `elevate` | `[]` | Password prompt instead of an operator, see [Permissions](#permissions) |
| `ssh_user` | `""` | SSH user, see [SSH](#ssh) |
| `signal` | `8` | Waybar refresh signal, must match the module's `signal` |
| `show_offline_peers` | `true` | Offline devices in tooltip and menu |
| `icons` | `◉ ○ ⇄ ✕` | Bar icons, no Nerd Font needed; a Nerd Font set is in the example. Optional extra keys `needs_login`, `starting` |

Commands are argument lists (no shell); `~` and `$VAR` in them are expanded.
Invalid entries fall back to their default and show a warning in the tooltip.

## SSH

"Open SSH" runs `ssh <magicdns-name>` in the configured `terminal`, which must
accept the command as separate arguments (foot, alacritty, kitty). User and key
come from `~/.ssh/config`; `ssh_user` only overrides the user. Example:

```
Host *.ts.net
    User alice
    IdentityFile ~/.ssh/id_ed25519
```

Alternatively enable [Tailscale SSH](https://tailscale.com/kb/1193/tailscale-ssh)
on the target (`tailscale set --ssh`); then no keys are needed. If the
connection is lost or the login fails (ssh exit 255), the terminal stays open.

## Commands

| Command | Purpose |
|---|---|
| `tailbar status` | JSON for Waybar |
| `tailbar toggle` | Connect / disconnect (e.g. for a key binding) |
| `tailbar menu` | Open the launcher menu |
| `tailbar peers` | Device table in the terminal (debugging) |
| `tailbar --version` | Show the version |

Set `TAILBAR_DEBUG=1` to log every command and whether connecting used the
LocalAPI or the `tailscale up` fallback (stderr).

## Troubleshooting

| Symptom | Check |
|---|---|
| Error icon in the bar | Run `tailbar status` or `tailbar peers` in a terminal; is `tailscaled` running? |
| Connect / exit node fails with "access denied" | [Permissions](#permissions); `TAILBAR_DEBUG=1 tailbar toggle` |
| Bar updates only after the interval | `signal` in tailbar config and Waybar module must match |
| No notifications | Is a notification daemon running? Messages are also printed to stderr. |
| Menu does not open | Is the launcher installed? `TAILBAR_DEBUG=1 tailbar menu` shows its exit code and stderr. |
| Tooltip shows "⚠ Config" | Fix the named option in `config.toml` |

## Development

Run from the repository root. See [AGENTS.md](AGENTS.md) for project rules and [docs/DESIGN.md](docs/DESIGN.md)
for design decisions.

```sh
make test     # pytest, no Tailscale needed (fixtures + mocked subprocess)
make lint     # ruff
make bench    # timing of `tailbar status` against a fake tailscale
python3 scripts/demo.py   # demo config with fixture data, e.g. for screenshots
```

Manual tests on a real host: [TESTING.md](TESTING.md).

## License

[MIT](LICENSE). tailbar only calls the `tailscale` CLI and the tailscaled
LocalAPI; it contains no Tailscale code.
