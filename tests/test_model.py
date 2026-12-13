import copy
from datetime import UTC, datetime

import pytest

from tailbar.model import ParseError, Status, parse_status, parse_time
from tests.conftest import load_fixture, load_state


@pytest.mark.parametrize(
    ("fixture", "status"),
    [
        ("connected", Status.CONNECTED),
        ("exit_node", Status.EXIT_NODE),
        ("stopped", Status.DISCONNECTED),
        ("needs_login", Status.NEEDS_LOGIN),
        ("starting", Status.STARTING),
        ("peers_offline_relay", Status.CONNECTED),
        ("special_chars", Status.CONNECTED),
    ],
)
def test_status_per_fixture(fixture, status):
    assert load_state(fixture).status is status


@pytest.mark.parametrize(
    ("backend", "status"),
    [
        ("NeedsMachineAuth", Status.NEEDS_LOGIN),
        ("NoState", Status.STARTING),
        ("SomethingNew", Status.ERROR),
    ],
)
def test_other_backend_states(backend, status):
    data = load_fixture("connected")
    data["BackendState"] = backend
    assert parse_status(data).status is status


def test_connected_basics():
    state = load_state("connected")
    assert state.tailnet_name == "alice@example.com"
    assert state.magic_dns_suffix == "tail1a2b3c.ts.net"
    assert state.self_node.hostname == "laptop"
    assert state.self_node.ipv4 == "100.101.102.1"
    assert state.self_node.ipv6 == "fd7a:115c:a1e0::1"
    assert state.exit_node is None
    assert state.is_running


def test_sharee_nodes_are_hidden():
    names = [p.name for p in load_state("connected").peers]
    assert "bobs-mac" not in names
    assert len(names) == 5


def test_peers_sorted_online_first_then_alphabetically():
    peers = load_state("connected").peers
    assert [(p.online, p.name) for p in peers] == [
        (True, "ams-exit"),
        (True, "pixel"),
        (True, "server"),
        (False, "nas"),
        (False, "workstation"),
    ]


def test_peer_fields():
    peers = {p.name: p for p in load_state("connected").peers}
    server = peers["server"]
    assert server.direct and server.cur_addr == "192.0.2.2:41641"
    assert server.dns_name == "server.tail1a2b3c.ts.net"  # trailing dot stripped
    assert server.os == "linux"
    pixel = peers["pixel"]
    assert not pixel.direct and pixel.relay == "ams"
    # Name comes from the MagicDNS label, not the (differently cased) HostName.
    assert peers["workstation"].hostname == "Workstation"
    assert peers["nas"].last_seen == datetime(2026, 11, 19, 9, 30, tzinfo=UTC)
    assert peers["ams-exit"].exit_node_option
    assert [p.name for p in load_state("connected").exit_node_options] == [
        "ams-exit",
        "workstation",
    ]


def test_exit_node_from_peer_flag():
    state = load_state("exit_node")
    assert state.exit_node.name == "ams-exit"
    assert state.exit_node.ipv4 == "100.101.102.5"


def test_exit_node_from_exit_node_status_only():
    data = load_fixture("exit_node")
    for peer in data["Peer"].values():
        peer["ExitNode"] = False
    assert parse_status(data).exit_node.name == "ams-exit"


def test_exit_node_placeholder_when_not_in_peer_list():
    data = load_fixture("exit_node")
    data["Peer"] = {}
    exit_node = parse_status(data).exit_node
    assert exit_node.ipv4 == "100.101.102.5"  # prefix length stripped
    assert exit_node.ipv6 == "fd7a:115c:a1e0::5"
    assert exit_node.name == "100.101.102.5"


def test_null_peer_and_tailnet():
    state = load_state("needs_login")
    assert state.peers == ()
    assert state.tailnet_name == ""
    assert state.self_node.ipv4 == ""
    assert state.auth_url.startswith("https://login.tailscale.com/")
    assert state.health


def test_offline_and_relay_details():
    peers = {p.name: p for p in load_state("peers_offline_relay").peers}
    assert peers["never-seen"].last_seen is None
    # Nanosecond timestamps are truncated, not rejected.
    assert peers["recent"].last_seen == datetime(2026, 11, 22, 11, 59, 30, 123456, tzinfo=UTC)
    assert peers["relay-norelay"].relay == ""
    assert not any(p.direct for p in peers.values())


def test_special_chars_are_kept_verbatim():
    state = load_state("special_chars")
    assert state.self_node.hostname == 'Mi\'s <Laptop> & "Co"'
    peers = {p.hostname: p for p in state.peers}
    # No MagicDNS name -> falls back to HostName.
    assert peers["Café-PC <old> & new"].name == "Café-PC <old> & new"
    assert peers["tom&jerry"].name == "tom-jerry"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-11-22T10:00:00Z", datetime(2026, 11, 22, 10, tzinfo=UTC)),
        ("2026-11-22T10:00:00.5Z", datetime(2026, 11, 22, 10, 0, 0, 500000, tzinfo=UTC)),
        ("2026-11-22T11:00:00+01:00", datetime(2026, 11, 22, 10, tzinfo=UTC)),
        ("0001-01-01T00:00:00Z", None),
        ("", None),
        (None, None),
        (42, None),
        ("not a date", None),
    ],
)
def test_parse_time(value, expected):
    assert parse_time(value) == expected


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: [],
        lambda d: {k: v for k, v in d.items() if k != "BackendState"},
        lambda d: {**d, "Peer": ["not", "a", "dict"]},
        lambda d: {**d, "Peer": {"x": "not a dict"}},
    ],
)
def test_parse_errors(mutate):
    with pytest.raises(ParseError):
        parse_status(mutate(copy.deepcopy(load_fixture("connected"))))


def test_tolerates_missing_and_wrongly_typed_fields():
    data = {
        "BackendState": "Running",
        "Self": {"HostName": 7, "TailscaleIPs": "nope"},
        "Peer": {"k": {"Online": "yes", "TailscaleIPs": [1, "100.101.102.7"]}},
        "CurrentTailnet": "oops",
        "Health": ["ok", 3],
    }
    state = parse_status(data)
    assert state.self_node.hostname == ""
    peer = state.peers[0]
    assert peer.online is False  # only a real true counts
    assert peer.name == "100.101.102.7"
    assert state.health == ("ok",)
