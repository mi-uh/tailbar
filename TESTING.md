# Manual host tests

The automated tests (`make test`) only use fixtures and mocks. This checklist
covers what needs a real host with tailscaled.

## Prerequisites

- tailbar installed (`./install.sh` on the host), [permissions](README.md#permissions)
  set up, Waybar module configured.
- At least one other device online; ideally one exit node and one offline device.
- **Warning:** disconnecting and exit-node changes interrupt Tailscale
  connections. Do not run them over an SSH session that uses Tailscale.

Open a terminal; run commands as your user, not root.

## Status

- [ ] `tailbar status` prints one JSON line; `class` matches `tailscale status`.
- [ ] Tooltip: tailnet, host, IPs, devices online first, `direct` / `relay …`,
      "last seen … ago" for offline devices.
- [ ] `tailbar peers` shows the same devices.
- [ ] `make bench` (from the repository root) and `time tailbar status`: below 200 ms.

## Toggle and LocalAPI

- [ ] Operator: `tailscale down`, then `TAILBAR_DEBUG=1 tailbar toggle`:
      expect `connect: LocalAPI PATCH /localapi/v0/prefs ok`
      (confirmed with tailscale 1.104.7). `HTTP 403` means no operator is set.
- [ ] Toggle again: disconnects (`tailscale down`), notification shown.
- [ ] Password prompt: remove the operator (`sudo tailscale set --operator=`),
      set `elevate = ["pkexec"]` and `tailscale = ["/usr/bin/tailscale"]`.
      Toggle and exit node ask for the password; cancelling the dialog shows
      "Authentication cancelled".
- [ ] After each action the bar updates immediately (signal).

## Menu

Repeat with each launcher you use (`launcher` in `config.toml`):

- [ ] Left and right click open the menu; layout as in the README.
- [ ] Two devices with similar names: the selected one is used.
- [ ] Escape in the main menu and in a sub-menu: no action, no notification.
- [ ] Free text instead of an entry + Enter: no action
      (unverified what `fuzzel --index` prints for free text).
- [ ] With the launcher missing: notification "Program not found".
      Note: a launcher error cannot be told apart from Escape;
      `TAILBAR_DEBUG=1 tailbar menu` shows exit code and stderr.

## Actions

- [ ] Exit node: select a device → `tailscale status` shows it; bar shows its name.
- [ ] Exit node "None" clears it (also check after using `auto:any`).
- [ ] Copy IPv4 and MagicDNS name: paste works; the menu returns immediately.
- [ ] SSH opens a terminal; user and key come from `~/.ssh/config`.
- [ ] SSH to a device that rejects the login: the terminal stays open with the error.
- [ ] Ping: a direct device and a relayed one both report "pong from …".
- [ ] Ping an offline device: error notification ("no reply").
- [ ] "Open admin console" opens the browser.

## Error cases

- [ ] `tailscale = ["/nonexistent"]` in the config: bar shows `error`, no traceback.
- [ ] `sudo systemctl stop tailscaled`: bar shows `error` with the CLI message;
      `sudo systemctl start tailscaled` afterwards.
- [ ] Broken `config.toml`: bar still works and shows "⚠ Config".
