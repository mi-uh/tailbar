import pytest

from tailbar import actions, cli, localapi, proc
from tailbar.config import Config
from tests.conftest import completed, fixture_text, route


@pytest.fixture
def lapi(monkeypatch):
    """Mock the LocalAPI call; record calls, configurable result."""
    state = {"calls": [], "error": None}

    def fake_set_want_running(want, *, socket_path, timeout=5.0):
        state["calls"].append((want, socket_path))
        if state["error"] is not None:
            raise state["error"]

    monkeypatch.setattr(localapi, "set_want_running", fake_set_want_running)
    return state


def commands(fake_run) -> list[list[str]]:
    return [c["args"] for c in fake_run.calls]


def status_route(fake_run, fixture, extra=None):
    table = {("tailscale", "status"): completed(fixture_text(fixture)), **(extra or {})}
    return route(fake_run, table)


# ----------------------------------------------------------------- connect


def test_connect_via_localapi(fake_run, lapi):
    outcome = actions.connect(Config())
    assert outcome.ok
    assert lapi["calls"] == [(True, "/var/run/tailscale/tailscaled.sock")]
    assert commands(fake_run) == []  # no CLI fallback needed


def test_connect_uses_socket_from_configured_cli(fake_run, lapi):
    actions.connect(Config(tailscale=["tailscale", "--socket=/run/ts.sock"]))
    assert lapi["calls"] == [(True, "/run/ts.sock")]


@pytest.mark.parametrize(
    "error",
    [
        localapi.LocalAPIError("HTTP 403: prefs write access denied"),
        RuntimeError("something odd in the LocalAPI client"),
    ],
)
def test_connect_falls_back_to_bare_tailscale_up(fake_run, lapi, error):
    lapi["error"] = error
    outcome = actions.connect(Config())
    assert outcome.ok
    # Exactly `tailscale up` – any flag would disable the bare-up special case.
    assert commands(fake_run) == [["tailscale", "up"]]
    assert fake_run.calls[0]["timeout"] == actions.UP_TIMEOUT
    assert fake_run.calls[0]["shell"] is False


def test_connect_fallback_error_reports_stderr(fake_run, lapi):
    lapi["error"] = localapi.LocalAPIError("Socket not found: /x")
    route(
        fake_run,
        {
            ("tailscale", "up"): completed(
                stderr="Error: changing settings via 'tailscale up' requires mentioning all",
                returncode=1,
            )
        },
    )
    outcome = actions.connect(Config())
    assert not outcome.ok
    assert "requires mentioning all" in outcome.body
    assert "Socket not found" in outcome.body


def test_connect_fallback_timeout(fake_run, lapi):
    lapi["error"] = localapi.LocalAPIError("x")
    route(fake_run, {("tailscale", "up"): proc.subprocess.TimeoutExpired(["tailscale"], 30)})
    outcome = actions.connect(Config())
    assert not outcome.ok
    assert "takes too long" in outcome.title


# -------------------------------------------------------------- disconnect


def test_disconnect(fake_run):
    assert actions.disconnect(Config()).ok
    assert commands(fake_run) == [["tailscale", "down"]]


def test_disconnect_error(fake_run):
    route(fake_run, {("tailscale", "down"): completed(stderr="access denied", returncode=1)})
    outcome = actions.disconnect(Config())
    assert not outcome.ok
    assert "access denied" in outcome.body


# ------------------------------------------------------------------ toggle


@pytest.mark.parametrize("fixture", ["connected", "exit_node", "starting"])
def test_toggle_disconnects_when_up(fake_run, lapi, fixture):
    status_route(fake_run, fixture)
    outcome = actions.toggle(Config())
    assert outcome.ok
    assert commands(fake_run)[-1] == ["tailscale", "down"]
    assert lapi["calls"] == []


def test_toggle_connects_when_stopped(fake_run, lapi):
    status_route(fake_run, "stopped")
    assert actions.toggle(Config()).ok
    assert lapi["calls"] == [(True, localapi.DEFAULT_SOCKET)]
    assert commands(fake_run) == [["tailscale", "status", "--json"]]


def test_toggle_needs_login_does_nothing(fake_run, lapi):
    status_route(fake_run, "needs_login")
    outcome = actions.toggle(Config())
    assert not outcome.ok
    assert "tailscale login" in outcome.body
    assert commands(fake_run) == [["tailscale", "status", "--json"]]
    assert lapi["calls"] == []


def test_toggle_unknown_backend_state(fake_run, lapi):
    route(fake_run, {("tailscale", "status"): completed('{"BackendState": "Weird"}')})
    outcome = actions.toggle(Config())
    assert not outcome.ok
    assert outcome.body == "Weird"


def test_toggle_tailscaled_unreachable(fake_run, lapi):
    route(fake_run, {("tailscale", "status"): FileNotFoundError()})
    outcome = actions.toggle(Config())
    assert not outcome.ok
    assert "Program not found" in outcome.body


# ------------------------------------------------- report: notify + signal


def test_report_notifies_then_signals(fake_run, capsys):
    code = actions.report(Config(signal=9), actions.Outcome(True, "Titel", "Text"))
    assert code == 0
    assert commands(fake_run) == [
        ["notify-send", "--app-name=tailbar", "--urgency=normal", "Titel", "Text"],
        ["pkill", "-x", "-RTMIN+9", "waybar"],
    ]
    assert "tailbar: Titel: Text" in capsys.readouterr().err


def test_report_error_is_critical_and_escaped(fake_run):
    code = actions.report(Config(), actions.Outcome(False, "Error", "a <b> & c"))
    assert code == 1
    assert commands(fake_run)[0] == [
        "notify-send",
        "--app-name=tailbar",
        "--urgency=critical",
        "Error",
        "a &lt;b&gt; &amp; c",
    ]


def test_report_uses_configured_notify_command(fake_run):
    actions.report(Config(notify=["dunstify", "-t", "3000"]), actions.Outcome(True, "T"))
    assert commands(fake_run)[0] == [
        "dunstify",
        "-t",
        "3000",
        "--app-name=tailbar",
        "--urgency=normal",
        "T",
    ]


def test_report_survives_missing_notify_send_and_pkill(fake_run, capsys):
    route(fake_run, {("notify-send",): FileNotFoundError(), ("pkill",): FileNotFoundError()})
    assert actions.report(Config(), actions.Outcome(True, "T", "B")) == 0
    err = capsys.readouterr().err
    assert "tailbar: T: B" in err  # message still reaches the user
    assert "Notification failed (Program not found: notify-send)" in err
    assert "Waybar signal failed (Program not found: pkill)" in err


def test_report_pkill_no_waybar_running_is_fine(fake_run, capsys):
    route(fake_run, {("pkill",): completed(returncode=1)})
    actions.report(Config(), actions.Outcome(True, "T"))
    assert "Waybar signal" not in capsys.readouterr().err


def test_report_pkill_real_error(fake_run, capsys):
    route(fake_run, {("pkill",): completed(stderr="bad signal", returncode=2)})
    actions.report(Config(), actions.Outcome(True, "T"))
    assert "Waybar signal failed: bad signal" in capsys.readouterr().err


# ---------------------------------------------------------------- CLI level


def test_cli_toggle_end_to_end(fake_run, lapi, write_config):
    write_config("signal = 11")
    status_route(fake_run, "connected")
    assert cli.main(["toggle"]) == 0
    assert commands(fake_run) == [
        ["tailscale", "status", "--json"],
        ["tailscale", "down"],
        ["notify-send", "--app-name=tailbar", "--urgency=normal", "Tailscale disconnected"],
        ["pkill", "-x", "-RTMIN+11", "waybar"],
    ]


def test_cli_toggle_failure_exit_code_and_signal(fake_run, lapi):
    status_route(
        fake_run, "connected", {("tailscale", "down"): completed(stderr="nope", returncode=1)}
    )
    assert cli.main(["toggle"]) == 1
    assert commands(fake_run)[-1][0] == "pkill"  # Waybar is refreshed even on failure


def test_cli_toggle_internal_error_is_reported(fake_run, monkeypatch, capsys):
    def boom(cfg):
        raise ValueError("kaputt")

    monkeypatch.setattr(actions, "toggle", boom)
    assert cli.main(["toggle"]) == 1
    assert "ValueError: kaputt" in capsys.readouterr().err
    assert commands(fake_run)[0][:3] == ["notify-send", "--app-name=tailbar", "--urgency=critical"]


def test_cli_toggle_report_failure_never_tracebacks(fake_run, lapi, monkeypatch, capsys):
    status_route(fake_run, "connected")

    def broken_report(cfg, outcome):
        raise RuntimeError("report kaputt")

    monkeypatch.setattr(actions, "report", broken_report)
    assert cli.main(["toggle"]) == 1
    assert "report kaputt" in capsys.readouterr().err


def test_cli_toggle_config_warnings_to_stderr(fake_run, lapi, write_config, capsys):
    write_config("bogus = 1")
    status_route(fake_run, "connected")
    cli.main(["toggle"])
    assert "Config: Unknown option 'bogus'" in capsys.readouterr().err


# ------------------------------------------------- TAILBAR_DEBUG for connect


@pytest.mark.parametrize("value", ["1", "true", "yes", "on"])
def test_debug_reports_localapi_path(fake_run, lapi, monkeypatch, capsys, value):
    monkeypatch.setenv("TAILBAR_DEBUG", value)
    actions.connect(Config())
    err = capsys.readouterr().err
    assert "connect: LocalAPI PATCH /localapi/v0/prefs ok" in err
    assert "CLI: tailscale up" not in err


def test_debug_reports_cli_fallback_with_reason(fake_run, lapi, monkeypatch, capsys):
    monkeypatch.setenv("TAILBAR_DEBUG", "1")
    lapi["error"] = localapi.LocalAPIError("LocalAPI HTTP 403: prefs write access denied")
    actions.connect(Config())
    err = capsys.readouterr().err
    assert (
        "connect: LocalAPI not used (LocalAPI HTTP 403: prefs write access denied)"
        " -> CLI: tailscale up"
    ) in err
    assert "run: tailscale up" in err


@pytest.mark.parametrize("value", ["", "0", "false"])
def test_debug_off(fake_run, lapi, monkeypatch, capsys, value):
    monkeypatch.setenv("TAILBAR_DEBUG", value)
    actions.connect(Config())
    assert "debug" not in capsys.readouterr().err


def test_debug_never_touches_status_stdout(fake_run, monkeypatch, capsys):
    import json

    monkeypatch.setenv("TAILBAR_DEBUG", "1")
    route(fake_run, {("tailscale", "status"): completed(fixture_text("connected"))})
    cli.main(["status"])
    out, err = capsys.readouterr()
    assert json.loads(out)["class"] == "connected"
    assert "tailbar[debug]: run: tailscale status --json" in err


# ------------------------------------------------------- elevate (pkexec)


def elevated(**kw):
    return Config(elevate=["pkexec"], tailscale=["/usr/bin/tailscale"], **kw)


def test_elevate_skips_localapi_and_prefixes_up(fake_run, lapi):
    outcome = actions.connect(elevated())
    assert outcome.ok
    assert lapi["calls"] == []  # no operator: the LocalAPI would refuse anyway
    call = fake_run.calls[0]
    assert call["args"] == ["pkexec", "/usr/bin/tailscale", "up"]
    assert call["timeout"] == actions.ELEVATE_TIMEOUT  # time to type the password


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        (lambda c: actions.disconnect(c), ["pkexec", "/usr/bin/tailscale", "down"]),
        (
            lambda c: actions.set_exit_node(c, None),
            ["pkexec", "/usr/bin/tailscale", "set", "--exit-node="],
        ),
    ],
)
def test_elevate_prefixes_changing_commands(fake_run, action, expected):
    assert action(elevated()).ok
    assert fake_run.calls[0]["args"] == expected


def test_elevate_does_not_touch_read_only_commands(fake_run, lapi):
    status_route(fake_run, "connected")
    actions.toggle(elevated())
    assert fake_run.calls[0]["args"] == ["/usr/bin/tailscale", "status", "--json"]


def test_elevate_requires_absolute_tailscale_path(fake_run):
    outcome = actions.disconnect(Config(elevate=["pkexec"]))
    assert not outcome.ok
    assert "must be an absolute path" in outcome.body
    assert fake_run.calls == []  # nothing runs as root


@pytest.mark.parametrize(
    ("code", "message"),
    [
        (126, "Authentication cancelled"),
        (127, "Not authorized (is a polkit agent running?)"),
        (1, "pkexec: boom"),
    ],
)
def test_elevate_error_messages(fake_run, code, message):
    route(fake_run, {("pkexec",): completed(stderr="boom" if code == 1 else "", returncode=code)})
    outcome = actions.disconnect(elevated())
    assert not outcome.ok and outcome.body == message


def test_elevate_with_other_tool(fake_run):
    cfg = Config(elevate=["/usr/bin/doas"], tailscale=["/usr/bin/tailscale"])
    route(fake_run, {("/usr/bin/doas",): completed(stderr="denied", returncode=1)})
    outcome = actions.disconnect(cfg)
    assert outcome.body == "doas: denied"
