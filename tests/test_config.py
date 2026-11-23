from pathlib import Path

import pytest

from tailbar import config
from tailbar.config import DEFAULT_ICONS, Config


def test_defaults_when_file_missing():
    cfg = config.load()
    assert cfg == Config()
    assert cfg.launcher == ["fuzzel", "--dmenu"]
    assert cfg.clipboard == ["wl-copy"]
    assert cfg.terminal == ["foot", "-e"]
    assert cfg.tailscale == ["tailscale"]
    assert cfg.notify == ["notify-send"]
    assert cfg.signal == 8
    assert cfg.show_offline_peers is True
    assert cfg.icons == DEFAULT_ICONS
    assert cfg.warnings == []


def test_xdg_config_home_is_respected(tmp_path):
    assert config.config_path({"XDG_CONFIG_HOME": str(tmp_path)}) == str(
        tmp_path / "tailbar" / "config.toml"
    )


@pytest.mark.parametrize("env", [{}, {"XDG_CONFIG_HOME": ""}, {"XDG_CONFIG_HOME": "relative"}])
def test_xdg_fallback(env):
    assert config.config_path(env) == str(Path.home() / ".config" / "tailbar" / "config.toml")


def test_full_config(write_config):
    write_config(
        """
launcher = ["wofi", "--dmenu"]
clipboard = ["xclip", "-selection", "clipboard"]
terminal = ["alacritty", "-e"]
tailscale = ["/usr/bin/tailscale"]
notify = ["notify-send", "-a", "tailbar"]
ssh_user = "root"
signal = 9
show_offline_peers = false
icons = { connected = "C", exit_node = "E" }
"""
    )
    cfg = config.load()
    assert cfg.warnings == []
    assert cfg.launcher == ["wofi", "--dmenu"]
    assert cfg.clipboard == ["xclip", "-selection", "clipboard"]
    assert cfg.terminal == ["alacritty", "-e"]
    assert cfg.tailscale == ["/usr/bin/tailscale"]
    assert cfg.notify == ["notify-send", "-a", "tailbar"]
    assert cfg.ssh_user == "root"
    assert cfg.signal == 9
    assert cfg.show_offline_peers is False
    assert cfg.icons["connected"] == "C"
    assert cfg.icons["exit_node"] == "E"
    assert cfg.icons["error"] == DEFAULT_ICONS["error"]  # untouched keys keep defaults


@pytest.mark.parametrize(
    ("toml", "attr"),
    [
        ('launcher = "fuzzel --dmenu"', "launcher"),
        ("launcher = []", "launcher"),
        ('clipboard = ["wl-copy", 1]', "clipboard"),
        ("ssh_user = 5", "ssh_user"),
        ("signal = true", "signal"),
        ("signal = 0", "signal"),
        ("signal = 99", "signal"),
        ('signal = "8"', "signal"),
        ('show_offline_peers = "no"', "show_offline_peers"),
        ('icons = "x"', "icons"),
    ],
)
def test_invalid_values_fall_back_with_warning(write_config, toml, attr):
    write_config(toml)
    cfg = config.load()
    assert getattr(cfg, attr) == getattr(Config(), attr)
    assert len(cfg.warnings) == 1
    assert f"'{attr}'" in cfg.warnings[0]


def test_invalid_icon_entry(write_config):
    write_config("icons = { connected = 1, error = 'E' }")
    cfg = config.load()
    assert cfg.icons["connected"] == DEFAULT_ICONS["connected"]
    assert cfg.icons["error"] == "E"
    assert cfg.warnings == ["'icons.connected' must be a string"]


def test_unknown_key_warns(write_config):
    write_config("colour = 'blue'\nsignal = 3")
    cfg = config.load()
    assert cfg.signal == 3
    assert cfg.warnings == ["Unknown option 'colour'"]


def test_broken_toml_gives_defaults_and_warning(write_config):
    path = write_config("launcher = [")
    cfg = config.load()
    assert cfg.launcher == Config().launcher
    assert len(cfg.warnings) == 1
    assert str(path) in cfg.warnings[0]


def test_example_config_is_valid_and_documents_the_defaults():
    import tomllib

    example = Path(__file__).parent.parent / "examples" / "config.toml"
    with example.open("rb") as fh:
        cfg = config.from_dict(tomllib.load(fh))
    assert cfg.warnings == []
    assert cfg == Config()
    # Every option must be documented in the example.
    text = example.read_text(encoding="utf-8")
    for name in Config.__dataclass_fields__:
        if name != "warnings":
            assert f"\n{name} = " in text, name


# ------------------------------------------------------------- expansion

ENV = {"HOME": "/home/alice", "THEME": "/state/current", "EMPTY": ""}


@pytest.mark.parametrize(
    ("arg", "expected"),
    [
        ("fuzzel", "fuzzel"),
        ("~", "/home/alice"),
        ("~/bin/tool", "/home/alice/bin/tool"),
        ("--config=~/fuzzel.ini", "--config=/home/alice/fuzzel.ini"),
        ("--config=$THEME/fuzzel/fuzzel.ini", "--config=/state/current/fuzzel/fuzzel.ini"),
        ("${THEME}/x", "/state/current/x"),
        ("$EMPTY", ""),
        ("a~b", "a~b"),  # ~ only at the start of a value
        ("~user/x", "~user/x"),  # other users' homes are not expanded
        ("--opt=a=~/x", "--opt=a=~/x"),  # only directly after the first "="
    ],
)
def test_expand_arg(arg, expected):
    assert config.expand_arg(arg, ENV) == (expected, [])


def test_expand_arg_reports_unset_variables():
    assert config.expand_arg("--config=$NOPE/x/${ALSO}", ENV) == (
        "--config=$NOPE/x/${ALSO}",
        ["NOPE", "ALSO"],
    )


def test_config_lists_are_expanded(write_config, monkeypatch):
    monkeypatch.setenv("HOME", "/home/alice")
    monkeypatch.setenv("SWAY_NOIR_THEME_DIR", "/home/alice/.local/state/sway-noir/current")
    write_config(
        'launcher = ["fuzzel", "--dmenu", "--config=$SWAY_NOIR_THEME_DIR/fuzzel/fuzzel.ini"]\n'
        'tailscale = ["~/bin/tailscale"]\n'
        'ssh_user = "$USER"\n'
    )
    cfg = config.load()
    assert cfg.warnings == []
    assert cfg.launcher == [
        "fuzzel",
        "--dmenu",
        "--config=/home/alice/.local/state/sway-noir/current/fuzzel/fuzzel.ini",
    ]
    assert cfg.tailscale == ["/home/alice/bin/tailscale"]
    assert cfg.ssh_user == "$USER"  # only command lists are expanded


def test_unset_variable_in_config_warns(write_config, monkeypatch):
    monkeypatch.delenv("TAILBAR_NOPE", raising=False)
    write_config('launcher = ["fuzzel", "--config=$TAILBAR_NOPE/x.ini"]')
    cfg = config.load()
    assert cfg.launcher == ["fuzzel", "--config=$TAILBAR_NOPE/x.ini"]
    assert cfg.warnings == ["'launcher': variable $TAILBAR_NOPE is not set"]


def test_unknown_icon_name_warns(write_config):
    write_config('icons = { conected = "C", starting = "S" }')
    cfg = config.load()
    assert cfg.warnings == ["Unknown icon 'conected'"]
    assert "conected" not in cfg.icons
    assert cfg.icons["starting"] == "S"


def test_pyproject_version_matches_package():
    import tomllib

    from tailbar import __version__

    pyproject = Path(__file__).parent.parent / "pyproject.toml"
    with pyproject.open("rb") as fh:
        assert tomllib.load(fh)["project"]["version"] == __version__


def test_elevate_option(write_config):
    assert Config().elevate == []
    write_config('elevate = ["pkexec"]\ntailscale = ["/usr/bin/tailscale"]')
    cfg = config.load()
    assert cfg.warnings == []
    assert cfg.elevate == ["pkexec"]


def test_elevate_empty_list_is_allowed(write_config):
    write_config("elevate = []")
    cfg = config.load()
    assert cfg.warnings == [] and cfg.elevate == []


def test_elevate_invalid(write_config):
    write_config('elevate = "pkexec"')
    cfg = config.load()
    assert cfg.elevate == []
    assert cfg.warnings == ["'elevate' must be a list of strings"]
