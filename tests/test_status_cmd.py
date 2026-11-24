import json
import subprocess

import pytest

from tailbar import cli
from tests.conftest import FIXTURES


def run_status(capsys, *args) -> dict:
    assert cli.main(["status", *args]) == 0
    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert len(lines) == 1, captured.out
    assert captured.err == ""
    return json.loads(lines[0])


@pytest.mark.parametrize(
    ("fixture", "cls"),
    [
        ("connected", "connected"),
        ("exit_node", "exit-node"),
        ("stopped", "disconnected"),
        ("needs_login", "needs-login"),
        ("starting", "starting"),
        ("peers_offline_relay", "connected"),
        ("special_chars", "connected"),
    ],
)
def test_status_fixtures(capsys, fake_run, fixture, cls):
    fake_run.status_fixture(fixture)
    out = run_status(capsys)
    assert out["class"] == cls
    call = fake_run.calls[0]
    assert call["args"] == ["tailscale", "status", "--json"]
    assert call["shell"] is False
    assert call["timeout"] > 0


def test_explicit_waybar_format(capsys, fake_run):
    fake_run.status_fixture("connected")
    assert run_status(capsys, "--format", "waybar")["class"] == "connected"


def test_unknown_format_is_rejected(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["status", "--format", "polybar"])
    assert exc.value.code == 2


def test_configured_tailscale_binary(capsys, fake_run, write_config):
    write_config('tailscale = ["/opt/ts/tailscale", "--socket=/tmp/ts.sock"]')
    fake_run.status_fixture("connected")
    run_status(capsys)
    assert fake_run.calls[0]["args"] == [
        "/opt/ts/tailscale",
        "--socket=/tmp/ts.sock",
        "status",
        "--json",
    ]


@pytest.mark.parametrize(
    ("setup", "message"),
    [
        (lambda f: f.raise_(FileNotFoundError()), "Program not found: tailscale"),
        (
            lambda f: f.raise_(subprocess.TimeoutExpired(["tailscale"], 3)),
            "Timed out",
        ),
        (
            lambda f: f.fail(
                "failed to connect to local tailscaled; it doesn't appear to be running"
            ),
            "failed to connect to local tailscaled; it doesn&apos;t appear to be running",
        ),
        (lambda f: f.ok("this is not json"), "Invalid JSON"),
        (lambda f: f.ok(""), "Invalid JSON"),
        (lambda f: f.ok("[]"), "not an object"),
        (lambda f: f.ok("{}"), "BackendState"),
    ],
)
def test_errors_produce_error_json(capsys, fake_run, setup, message):
    setup(fake_run)
    out = run_status(capsys)
    assert out["class"] == out["alt"] == "error"
    assert message in out["tooltip"]


def test_unexpected_exception_still_produces_json(capsys, fake_run, monkeypatch):
    fake_run.status_fixture("connected")

    def boom(*_args, **_kwargs):
        raise RuntimeError("unerwartet")

    monkeypatch.setattr("tailbar.formatters.WaybarFormatter._tooltip", boom)
    out = run_status(capsys)
    assert out["class"] == "error"
    assert "RuntimeError: unerwartet" in out["tooltip"]


def test_unexpected_config_exception_still_produces_json(capsys, fake_run, monkeypatch):
    fake_run.status_fixture("connected")

    def boom():
        raise RuntimeError("config kaputt")

    monkeypatch.setattr("tailbar.config.load", boom)
    out = run_status(capsys)
    assert out["class"] == "connected"
    assert "config kaputt" in out["tooltip"]


def test_broken_config_does_not_break_status(capsys, fake_run, write_config):
    write_config("signal = [")
    fake_run.status_fixture("connected")
    out = run_status(capsys)
    assert out["class"] == "connected"
    assert "⚠ Config:" in out["tooltip"]


def test_config_affects_output(capsys, fake_run, write_config):
    write_config('show_offline_peers = false\nicons = { connected = "ON" }')
    fake_run.status_fixture("connected")
    out = run_status(capsys)
    assert out["text"] == "ON 4"
    assert "nas" not in out["tooltip"]


def test_fixture_files_are_valid_json():
    for path in FIXTURES.glob("*.json"):
        assert isinstance(json.loads(path.read_text(encoding="utf-8")), dict), path
