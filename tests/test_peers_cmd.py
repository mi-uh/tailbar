import pytest

from tailbar import cli
from tests.conftest import NOW, completed, fixture_text, route


class _FrozenDatetime:
    @staticmethod
    def now(tz=None):
        return NOW


@pytest.fixture(autouse=True)
def frozen(monkeypatch):
    monkeypatch.setattr("tailbar.cli.datetime", _FrozenDatetime)


def run_peers(fake_run, capsys, fixture):
    route(fake_run, {("tailscale", "status"): completed(fixture_text(fixture))})
    code = cli.main(["peers"])
    return code, capsys.readouterr()


def test_peers_table(fake_run, capsys):
    code, out = run_peers(fake_run, capsys, "exit_node")
    assert code == 0
    lines = out.out.splitlines()
    assert lines[:5] == [
        "Status:    connected via exit node (Running)",
        "Tailnet:   alice@example.com",
        "Host:      laptop  100.101.102.1 fd7a:115c:a1e0::1",
        "Exit node: ams-exit",
        "Devices:   4/6 online",
    ]
    table = lines[6:]
    assert table[0].split() == ["NAME", "OS", "IPV4", "CONNECTION"]
    assert table[1].startswith("●  laptop (this device)")
    assert table[2].startswith("●  ams-exit (exit node)")
    assert table[-1].startswith("○  workstation")
    assert "last seen 45 min ago" in table[-1]
    assert {line.index("100.101.102.") for line in table[1:]} == {table[0].index("IPV4")}


def test_peers_shows_offline_even_if_hidden_in_bar(fake_run, capsys, write_config):
    write_config("show_offline_peers = false")
    _, out = run_peers(fake_run, capsys, "connected")
    assert "nas" in out.out  # debugging aid: always the full list


def test_peers_hostile_names_stay_one_line(fake_run, capsys):
    _, out = run_peers(fake_run, capsys, "special_chars")
    assert "\x1b" not in out.out and "‮" not in out.out
    assert len([line for line in out.out.splitlines() if line.startswith(("●", "○"))]) == 5


def test_peers_without_peers(fake_run, capsys):
    code, out = run_peers(fake_run, capsys, "needs_login")
    assert code == 0
    assert "Devices:   0/0 online" in out.out
    assert "NAME" not in out.out


def test_peers_error(fake_run, capsys):
    route(fake_run, {("tailscale", "status"): FileNotFoundError()})
    assert cli.main(["peers"]) == 1
    out = capsys.readouterr()
    assert out.out == ""
    assert "Program not found: tailscale" in out.err
