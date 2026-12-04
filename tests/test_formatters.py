import dataclasses
import json
import xml.etree.ElementTree as ET
from datetime import timedelta

import pytest

from tailbar.config import Config
from tailbar.formatters import (
    FORMATTERS,
    WaybarFormatter,
    bar_text,
    connection_label,
    get_formatter,
    pango_escape,
    peer_rows,
    relative_time,
)
from tests.conftest import NOW, load_state

ALL_FIXTURES = [
    "connected",
    "exit_node",
    "stopped",
    "needs_login",
    "starting",
    "peers_offline_relay",
    "special_chars",
]


def render(name: str, config: Config | None = None) -> dict:
    out = WaybarFormatter().format_state(load_state(name), config or Config(), NOW)
    assert "\n" not in out  # Waybar reads one JSON object per line
    return json.loads(out)


def assert_valid_markup(tooltip: str) -> None:
    """Pango markup is XML; a parse error means broken escaping."""
    ET.fromstring(f"<markup>{tooltip}</markup>")


@pytest.mark.parametrize(
    ("delta", "text"),
    [
        (timedelta(seconds=0), "< 1 min ago"),
        (timedelta(seconds=59), "< 1 min ago"),
        (timedelta(minutes=1), "1 min ago"),
        (timedelta(minutes=59, seconds=59), "59 min ago"),
        (timedelta(hours=1), "1 h ago"),
        (timedelta(hours=23), "23 h ago"),
        (timedelta(days=1), "1 day ago"),
        (timedelta(days=40), "40 days ago"),
        (timedelta(minutes=-5), "< 1 min ago"),  # clock skew
    ],
)
def test_relative_time(delta, text):
    assert relative_time(NOW - delta, NOW) == text


def test_connection_labels():
    peers = {p.name: p for p in load_state("peers_offline_relay").peers}
    assert connection_label(peers["relay-a"], NOW) == "relay fra"
    assert connection_label(peers["relay-norelay"], NOW) == "relay"
    assert connection_label(peers["never-seen"], NOW) == "last seen: unknown"
    assert connection_label(peers["recent"], NOW) == "last seen < 1 min ago"
    server = next(p for p in load_state("connected").peers if p.name == "server")
    assert connection_label(server, NOW) == "direct"


def test_pango_escape():
    assert pango_escape("<a href='x'>&\"</a>") == (
        "&lt;a href=&apos;x&apos;&gt;&amp;&quot;&lt;/a&gt;"
    )


@pytest.mark.parametrize("fixture", ALL_FIXTURES)
def test_every_fixture_renders_valid_waybar_json(fixture):
    out = render(fixture)
    assert set(out) == {"text", "alt", "class", "tooltip", "percentage"}
    assert out["alt"] == out["class"]
    assert out["percentage"] == 0
    assert out["text"]
    assert_valid_markup(out["tooltip"])


@pytest.mark.parametrize(
    ("fixture", "cls", "text"),
    [
        ("connected", "connected", "◉ 4"),
        ("exit_node", "exit-node", "⇄ ams-exit 4"),
        ("stopped", "disconnected", "○"),
        ("needs_login", "needs-login", "○"),
        ("starting", "starting", "○"),
        ("peers_offline_relay", "connected", "◉ 4"),
    ],
)
def test_class_and_text(fixture, cls, text):
    out = render(fixture)
    assert out["class"] == cls
    assert out["text"] == text


def test_custom_icons_and_fallback():
    cfg = Config()
    cfg.icons.update(connected="C", disconnected="D", needs_login="L")
    assert bar_text(load_state("connected"), cfg) == "C 4"
    assert bar_text(load_state("needs_login"), cfg) == "L"
    assert bar_text(load_state("starting"), cfg) == "D"  # no "starting" icon -> disconnected


def test_tooltip_connected():
    tooltip = render("connected")["tooltip"]
    assert "Tailnet: alice@example.com" in tooltip
    assert "Host: laptop" in tooltip
    assert "IPv4: 100.101.102.1" in tooltip
    assert "IPv6: fd7a:115c:a1e0::1" in tooltip
    assert "Exit node: none" in tooltip
    assert "Devices (4/6 online)" in tooltip
    table = tooltip.split("<tt>", 1)[1]
    order = [table.index(n) for n in ("ams-exit", "pixel", "server", "nas", "workstation")]
    assert order == sorted(order), "online first, then alphabetical"
    assert "last seen 3 days ago" in tooltip
    assert "last seen 45 min ago" in tooltip
    assert "relay ams" in tooltip
    assert "android" in tooltip


def test_tooltip_rows_are_aligned():
    table = render("connected")["tooltip"].split("<tt>", 1)[1].split("</tt>")[0]
    rows = table.splitlines()
    ip_columns = {row.index("100.101.102.") for row in rows}
    assert len(ip_columns) == 1


def test_tooltip_exit_node():
    tooltip = render("exit_node")["tooltip"]
    assert "Exit node: ams-exit" in tooltip
    assert "ams-exit (exit node)" in tooltip


def test_tooltip_needs_login_shows_hint_and_link():
    tooltip = render("needs_login")["tooltip"]
    assert "tailscale login" in tooltip
    assert "https://login.tailscale.com/a/1a2b3c4d5e" in tooltip
    assert "Devices" not in tooltip


def test_tooltip_needs_login_without_auth_url_links_admin_console():
    state = load_state("needs_login")
    state = type(state)(**{**state.__dict__, "auth_url": ""})
    tooltip = json.loads(WaybarFormatter().format_state(state, Config(), NOW))["tooltip"]
    assert "https://login.tailscale.com/admin/machines" in tooltip


def test_tooltip_stopped():
    tooltip = render("stopped")["tooltip"]
    assert "disconnected" in tooltip
    assert "Click for the menu" not in tooltip
    assert "Tailscale is stopped." not in tooltip  # health warnings are hidden when stopped


def test_tooltip_shows_health_when_connected():
    state = load_state("connected")
    state = type(state)(**{**state.__dict__, "health": ("Not connected to home DERP region 10",)})
    tooltip = json.loads(WaybarFormatter().format_state(state, Config(), NOW))["tooltip"]
    assert "⚠ Not connected to home DERP region 10" in tooltip


def test_hide_offline_peers():
    cfg = Config(show_offline_peers=False)
    tooltip = render("connected", cfg)["tooltip"]
    assert "Devices (4/6 online)" in tooltip
    assert "nas" not in tooltip
    assert "workstation" not in tooltip
    assert "server" in tooltip


def test_hide_offline_peers_none_online():
    state = load_state("connected")
    offline_self = dataclasses.replace(state.self_node, online=False)
    state = dataclasses.replace(
        state, self_node=offline_self, peers=tuple(p for p in state.peers if not p.online)
    )
    out = WaybarFormatter().format_state(state, Config(show_offline_peers=False), NOW)
    assert "no devices online" in json.loads(out)["tooltip"]


def test_own_device_is_listed_first_without_connection():
    table = render("connected")["tooltip"].split("<tt>", 1)[1].split("</tt>")[0]
    first = table.splitlines()[0]
    assert first.startswith("●  laptop (this device)")
    assert first.rstrip().endswith("100.101.102.1")


def test_own_device_counted_as_offline_when_stopped():
    state = load_state("stopped")
    assert state.devices == (state.self_node,)
    assert state.online_devices == ()
    row = peer_rows(state.devices, NOW)[0]
    assert row[0] == "○"
    assert row[1] == "laptop (this device)"
    assert row[-1] == "disconnected"


def test_unregistered_own_device_not_counted():
    state = load_state("needs_login")
    assert state.self_node is not None and state.devices == ()


def test_special_chars_are_escaped():
    out = render("special_chars")
    tooltip = out["tooltip"]
    assert_valid_markup(tooltip)
    assert "<Laptop>" not in tooltip and "<alt>" not in tooltip and "<corp>" not in tooltip
    assert "Mi&apos;s &lt;Laptop&gt; &amp; &quot;Co&quot;" in tooltip
    assert "Café-PC &lt;old&gt; &amp; new" in tooltip
    assert "a&amp;b &lt;corp&gt;@example.com" in tooltip
    assert "relay &lt;fra&gt;" in tooltip
    # And the markup decodes back to the original text.
    text = "".join(ET.fromstring(f"<m>{tooltip}</m>").itertext())
    assert 'Mi\'s <Laptop> & "Co"' in text


def test_config_warnings_in_tooltip():
    cfg = Config(warnings=["Unknown option '<x>'"])
    tooltip = render("connected", cfg)["tooltip"]
    assert "⚠ Config: Unknown option &apos;&lt;x&gt;&apos;" in tooltip
    assert_valid_markup(tooltip)


def test_error_output():
    out = json.loads(WaybarFormatter().format_error("kaputt <&> 'x'", Config()))
    assert out["class"] == out["alt"] == "error"
    assert out["text"] == "✕"
    assert "kaputt &lt;&amp;&gt; &apos;x&apos;" in out["tooltip"]
    assert_valid_markup(out["tooltip"])


def test_registry():
    assert set(FORMATTERS) == {"waybar"}
    assert isinstance(get_formatter("waybar"), WaybarFormatter)


def test_hostile_names_are_cleaned_in_tooltip():
    tooltip = render("special_chars")["tooltip"]
    table = tooltip.split("<tt>", 1)[1].split("</tt>")[0]
    rows = table.split("\n")
    assert len(rows) == 5  # one row per device despite "\n" in a hostname
    assert "\x1b" not in tooltip and "‮" not in tooltip and "​" not in tooltip
    assert "evil line2 [31mredabc" in tooltip
    assert_valid_markup(tooltip)


def test_long_names_are_truncated():
    state = load_state("connected")
    long_peer = type(state.peers[0])(**{**state.peers[0].__dict__, "name": "x" * 200})
    state = type(state)(**{**state.__dict__, "peers": (long_peer,)})
    tooltip = json.loads(WaybarFormatter().format_state(state, Config(), NOW))["tooltip"]
    assert "x" * 47 + "…" in tooltip and "x" * 49 not in tooltip


def test_exit_node_name_is_escaped_in_bar_text():
    state = load_state("exit_node")
    hostile = dataclasses.replace(state.exit_node, name="<b>a&b</b>")
    state = dataclasses.replace(state, exit_node=hostile)
    text = json.loads(WaybarFormatter().format_state(state, Config(), NOW))["text"]
    assert text == "⇄ &lt;b&gt;a&amp;b&lt;/b&gt; 4"
    assert_valid_markup(text)


def test_config_icon_may_contain_markup():
    cfg = Config()
    cfg.icons["connected"] = "<span color='red'>●</span>"
    assert render("connected", cfg)["text"] == "<span color='red'>●</span> 4"
