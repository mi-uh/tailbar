import pytest

from tailbar import actions, cli, localapi, menu
from tailbar.config import Config
from tests.conftest import completed, fixture_text, load_state, route


class Launcher:
    """Scripted launcher: answers with queued indices (None = Escape).

    Records every menu it was shown (the stdin of the launcher call).
    """

    def __init__(self, fake_run, answers):
        self.fake_run = fake_run
        self.answers = list(answers)
        self.menus: list[list[str]] = []

    def __call__(self, args):
        self.menus.append(self.fake_run.calls[-1]["input"].rstrip("\n").split("\n"))
        answer = self.answers.pop(0) if self.answers else None
        if answer is None:
            return completed("", returncode=1)
        return completed(f"{answer}\n")


@pytest.fixture
def ui(fake_run):
    """Route `tailscale status` to a fixture and fuzzel to scripted answers."""

    def setup(fixture="connected", *answers, extra=None):
        launcher = Launcher(fake_run, answers)
        route(
            fake_run,
            {
                ("tailscale", "status"): completed(fixture_text(fixture)),
                ("fuzzel",): launcher,
                **(extra or {}),
            },
        )
        return launcher

    return setup


def cmds(fake_run):
    return [c["args"] for c in fake_run.calls if c["args"][0] != "fuzzel"]


# ------------------------------------------------------------------ main menu


def test_main_menu_layout(ui, fake_run):
    launcher = ui("connected")
    assert menu.run(Config()) is None  # Escape
    assert launcher.menus[0] == [
        "Disconnect",
        "Exit node: none",
        "● ams-exit",
        "● pixel",
        "● server",
        "○ nas",
        "○ workstation",
        "Open admin console",
    ]
    assert cmds(fake_run) == [["tailscale", "status", "--json"]]  # nothing else ran


def test_main_menu_stopped_offers_connect_and_hides_offline(ui):
    launcher = ui("stopped")
    menu.run(Config(show_offline_peers=False))
    assert launcher.menus[0][0] == "Connect"


def test_main_menu_hides_offline_peers_when_configured(ui):
    launcher = ui("connected")
    menu.run(Config(show_offline_peers=False))
    assert "○ nas" not in launcher.menus[0]


def test_main_menu_exit_node_label(ui):
    launcher = ui("exit_node")
    menu.run(Config())
    assert launcher.menus[0][1] == "Exit node: ams-exit"


def test_menu_sanitizes_hostile_names(ui):
    launcher = ui("special_chars")
    menu.run(Config())
    shown = launcher.menus[0]
    assert all("\x1b" not in s and "‮" not in s for s in shown)
    assert "● evil line2 [31mredabc" in shown
    assert len(shown) == 7  # one line per entry despite embedded newlines


def test_status_error_reports_instead_of_menu(fake_run):
    route(fake_run, {("tailscale", "status"): FileNotFoundError()})
    outcome = menu.run(Config())
    assert not outcome.ok and "not found" in outcome.body
    assert all(c["args"][0] != "fuzzel" for c in fake_run.calls)


def test_toggle_entry_disconnects(ui, fake_run):
    ui("connected", 0)
    outcome = menu.run(Config())
    assert outcome.ok
    assert cmds(fake_run)[-1] == ["tailscale", "down"]


def test_toggle_entry_connects(ui, fake_run, monkeypatch):
    calls = []
    monkeypatch.setattr(localapi, "set_want_running", lambda w, **kw: calls.append(w))
    ui("stopped", 0)
    assert menu.run(Config()).ok
    assert calls == [True]


def test_admin_console(ui, fake_popen):
    ui("connected", 7)
    outcome = menu.run(Config())
    assert outcome.ok
    assert fake_popen.calls[0]["args"] == ["xdg-open", "https://login.tailscale.com/admin/machines"]
    assert fake_popen.calls[0]["start_new_session"] is True


# -------------------------------------------------------------- exit node menu


def test_exit_node_submenu_and_set_by_ip(ui, fake_run):
    launcher = ui("connected", 1, 1)
    outcome = menu.run(Config())
    assert launcher.menus[1] == ["None (active)", "● ams-exit", "○ workstation"]
    assert outcome.ok and outcome.title == "Exit node: ams-exit"
    assert cmds(fake_run)[-1] == ["tailscale", "set", "--exit-node=100.101.102.5"]


def test_exit_node_clear(ui, fake_run):
    launcher = ui("exit_node", 1, 0)
    menu.run(Config())
    assert launcher.menus[1] == ["None", "● ams-exit (active)", "○ workstation"]
    assert cmds(fake_run)[-1] == ["tailscale", "set", "--exit-node="]


def test_exit_node_hostile_name_still_set_by_ip(ui, fake_run):
    launcher = ui("special_chars", 1, 1)
    menu.run(Config())
    assert launcher.menus[1][1] == "● -oProxyCommand=x"
    assert cmds(fake_run)[-1] == ["tailscale", "set", "--exit-node=100.101.102.5"]


def test_exit_node_set_error(ui, fake_run):
    ui(
        "connected",
        1,
        1,
        extra={("tailscale", "set"): completed(stderr="no such node", returncode=1)},
    )
    outcome = menu.run(Config())
    assert not outcome.ok and "no such node" in outcome.body


def test_exit_node_submenu_escape(ui, fake_run):
    ui("connected", 1, None)
    assert menu.run(Config()) is None
    assert cmds(fake_run) == [["tailscale", "status", "--json"]]


# ------------------------------------------------------------------ peer menu


def test_peer_submenu_layout(ui):
    launcher = ui("connected", 4)  # ● server
    menu.run(Config())
    assert launcher.menus[1] == [
        "Copy IPv4 (100.101.102.2)",
        "Copy MagicDNS name (server.tail1a2b3c.ts.net)",
        "Open SSH (server.tail1a2b3c.ts.net)",  # no user: ~/.ssh/config decides
        "Ping",
    ]


def test_peer_submenu_shows_configured_ssh_user(ui):
    launcher = ui("connected", 4)
    menu.run(Config(ssh_user="root"))
    assert launcher.menus[1][2] == "Open SSH (root@server.tail1a2b3c.ts.net)"


def test_copy_ipv4(ui, fake_run):
    ui("connected", 4, 0)
    outcome = menu.run(Config())
    assert outcome.ok and outcome.body == "100.101.102.2"
    call = next(c for c in fake_run.calls if c["args"] == ["wl-copy"])
    assert call["input"] == "100.101.102.2"
    assert call["stdout"] is not None and "capture_output" not in call  # detached output


def test_copy_magicdns_with_configured_clipboard(ui, fake_run):
    ui("connected", 4, 1)
    menu.run(Config(clipboard=["xclip", "-selection", "clipboard"]))
    call = next(c for c in fake_run.calls if c["args"][0] == "xclip")
    assert call["input"] == "server.tail1a2b3c.ts.net"


def test_copy_failure(ui, fake_run):
    ui("connected", 4, 0, extra={("wl-copy",): FileNotFoundError()})
    outcome = menu.run(Config())
    assert not outcome.ok and "wl-copy" in outcome.body


def test_ssh_without_user_lets_ssh_config_decide(ui, fake_popen):
    ui("connected", 4, 2)
    outcome = menu.run(Config())
    assert outcome.ok and outcome.body == "server.tail1a2b3c.ts.net"
    call = fake_popen.calls[0]
    assert call["args"] == [
        "foot",
        "-e",
        "sh",
        "-c",
        actions.SSH_WRAPPER,
        "tailbar-ssh",
        "server.tail1a2b3c.ts.net",  # passed as "$1", never part of the script
    ]
    assert call["shell"] is False


def test_ssh_with_configured_user(ui, fake_popen):
    ui("connected", 4, 2)
    outcome = menu.run(Config(ssh_user="root"))
    assert outcome.ok
    assert fake_popen.calls[0]["args"][-1] == "root@server.tail1a2b3c.ts.net"


def test_ssh_with_other_terminal(ui, fake_popen):
    ui("connected", 4, 2)
    menu.run(Config(terminal=["alacritty", "-e"]))
    assert fake_popen.calls[0]["args"][:4] == ["alacritty", "-e", "sh", "-c"]


def test_ssh_terminal_fails_immediately(ui, fake_popen):
    fake_popen.exit_code = 2
    fake_popen.stderr_text = "foot: bad option"
    ui("connected", 4, 2)
    outcome = menu.run(Config())
    assert not outcome.ok and outcome.title == "SSH ended immediately"
    assert "foot: bad option" in outcome.body
    assert "Run 'ssh server.tail1a2b3c.ts.net' in a terminal" in outcome.body


def test_ssh_terminal_missing(ui, fake_popen):
    fake_popen.error = FileNotFoundError()
    ui("connected", 4, 2)
    outcome = menu.run(Config(terminal=["kitty"]))
    assert not outcome.ok and outcome.title == "SSH terminal failed"
    assert outcome.body == "Program not found: kitty"  # it never started


def test_peer_submenu_label_for_invalid_ssh_user(ui):
    launcher = ui("connected", 4)
    menu.run(Config(ssh_user="bad user"))
    assert launcher.menus[1][2] == "Open SSH (invalid SSH user)"


def test_ssh_rejects_leading_dash_name(ui, fake_popen):
    # special_chars: 0 Connect/Disconnect, 1 Exit node, then the peers; look up
    # the hostile "-oProxyCommand" entry by its label
    launcher = ui("special_chars", None)
    menu.run(Config())
    index = launcher.menus[0].index("● -oProxyCommand=x")
    ui("special_chars", index, 2)
    outcome = menu.run(Config())
    assert not outcome.ok and outcome.title == "SSH refused"
    assert fake_popen.calls == []


def test_ssh_rejects_bad_user(ui, fake_popen):
    ui("connected", 4, 2)
    outcome = menu.run(Config(ssh_user="-oProxyCommand=evil"))
    assert not outcome.ok and "SSH user" in outcome.body
    assert fake_popen.calls == []


def test_peer_without_magicdns_has_no_ssh(ui):
    launcher = ui("special_chars", None)
    menu.run(Config())
    index = launcher.menus[0].index("● Café-PC <old> & new")
    launcher = ui("special_chars", index, None)
    menu.run(Config())
    assert launcher.menus[1] == ["Copy IPv4 (100.101.102.2)", "Ping"]


def test_ping(ui, fake_run):
    pong = "pong from server (100.101.102.2) via 192.0.2.2:41641 in 3ms\n"
    ui("connected", 4, 3, extra={("tailscale", "ping"): completed(pong)})
    outcome = menu.run(Config())
    assert outcome.ok and outcome.body == pong.strip()
    assert cmds(fake_run)[-1] == [
        "tailscale",
        "ping",
        "--c=1",
        "--until-direct=false",
        "100.101.102.2",
    ]


def test_ping_no_reply(ui):
    ui(
        "connected",
        4,
        3,
        extra={
            ("tailscale", "ping"): completed(
                'ping "100.101.102.2" timed out\n', "no reply", returncode=1
            )
        },
    )
    outcome = menu.run(Config())
    assert not outcome.ok and "no reply" in outcome.body


# --------------------------------------------------------------- validators


@pytest.mark.parametrize(
    ("name", "ok"),
    [
        ("server.tail1a2b3c.ts.net", True),
        ("a-b.c", True),
        ("-oProxyCommand=x.ts.net", False),
        ("-server.ts.net", False),
        ("server", False),  # not a FQDN
        ("ser ver.ts.net", False),
        ("server.ts.net;rm", False),
        ("Server.ts.net", False),
        ("a" * 64 + ".ts.net", False),
        ("", False),
    ],
)
def test_valid_magicdns_name(name, ok):
    assert actions.valid_magicdns_name(name) is ok


def test_set_exit_node_without_ip():
    peer = load_state("connected").peers[0]
    peer = type(peer)(**{**peer.__dict__, "ipv4": "", "ipv6": "not-an-ip"})
    outcome = actions.set_exit_node(Config(), peer)
    assert not outcome.ok


# ------------------------------------------------------------------------ CLI


def test_cli_menu_escape_is_silent(ui, fake_run, capsys):
    ui("connected")
    assert cli.main(["menu"]) == 0
    assert cmds(fake_run) == [["tailscale", "status", "--json"]]  # no notify, no pkill
    assert capsys.readouterr().err == ""


def test_cli_menu_action_notifies_and_signals(ui, fake_run):
    ui("connected", 4, 0)
    assert cli.main(["menu"]) == 0
    assert [c[0] for c in cmds(fake_run)] == ["tailscale", "wl-copy", "notify-send", "pkill"]


def test_cli_menu_launcher_missing(ui, fake_run):
    ui("connected", extra={("fuzzel",): FileNotFoundError()})
    assert cli.main(["menu"]) == 1
    notify = next(c for c in cmds(fake_run) if c[0] == "notify-send")
    assert "Program not found: fuzzel" in notify[-1]


def test_ssh_label_keeps_host_with_long_user(ui):
    launcher = ui("connected", 4)
    menu.run(Config(ssh_user="u" * 60))
    label = launcher.menus[1][2]
    assert label.endswith("@server.tail1a2b3c.ts.net)")  # user is shortened, host is not
    assert "u" * 31 + "…" in label


def test_invalid_ssh_entry_refuses_without_starting_terminal(ui, fake_popen):
    ui("connected", 4, 2)
    outcome = menu.run(Config(ssh_user="bad user"))
    assert not outcome.ok and outcome.title == "SSH refused"
    assert fake_popen.calls == []


def test_unknown_backend_state_has_no_toggle_entry(ui, fake_run):
    data = fixture_text("connected").replace('"BackendState": "Running"', '"BackendState": "Weird"')
    launcher = ui("connected", extra={("tailscale", "status"): completed(data)})
    menu.run(Config())
    assert launcher.menus[0][0] == "Exit node: none"
    assert "Connect" not in launcher.menus[0] and "Disconnect" not in launcher.menus[0]


def test_notification_titles_use_cleaned_names(ui, fake_run):
    data = fixture_text("connected").replace(
        '"DNSName": "server.tail1a2b3c.ts.net."', '"DNSName": ""'
    )
    data = data.replace('"HostName": "server"', '"HostName": "evil\\nname\\u202e"')
    pong = "pong from x (100.101.102.2) via 192.0.2.2:41641 in 3ms\n"
    launcher = ui(
        "connected",
        None,
        extra={("tailscale", "status"): completed(data), ("tailscale", "ping"): completed(pong)},
    )
    menu.run(Config())
    index = launcher.menus[0].index("● evil name")
    ui(
        "connected",
        index,
        1,
        extra={("tailscale", "status"): completed(data), ("tailscale", "ping"): completed(pong)},
    )
    outcome = menu.run(Config())
    assert outcome.title == "Ping evil name"
