import pytest

from tailbar import launcher
from tailbar.config import Config
from tests.conftest import completed, route

ITEMS = ["Connect", "Exit node: none", "● server", "● server", "Open admin console"]


def launch(fake_run, cfg, reply, items=ITEMS):
    route(fake_run, {(cfg.launcher[0],): reply})
    return launcher.choose(cfg, "Tailscale", items)


# fuzzel --------------------------------------------------------------------


def test_fuzzel_uses_index(fake_run):
    cfg = Config()
    assert launch(fake_run, cfg, completed("3\n")) == 3  # second "● server", not the first
    call = fake_run.calls[0]
    assert call["args"] == ["fuzzel", "--dmenu", "--index", "--prompt=Tailscale: "]
    assert call["input"] == "\n".join(ITEMS) + "\n"  # plain labels, no numbering
    assert call["shell"] is False and call["timeout"] == launcher.TIMEOUT


def test_fuzzel_index_not_duplicated(fake_run):
    cfg = Config(launcher=["/usr/bin/fuzzel", "--dmenu", "--index"])
    launch(fake_run, cfg, completed("0"))
    assert fake_run.calls[0]["args"].count("--index") == 1


@pytest.mark.parametrize("out", ["-1\n", "5\n", "99", "server", "", "1.5"])
def test_index_out_of_range_or_text_is_cancel(fake_run, out):
    assert launch(fake_run, Config(), completed(out)) is None


def test_escape_is_cancel(fake_run):
    assert launch(fake_run, Config(), completed("", returncode=1)) is None


def test_missing_launcher_raises(fake_run):
    from tailbar import proc

    with pytest.raises(proc.CommandError, match="not found: fuzzel"):
        launch(fake_run, Config(), FileNotFoundError())


# rofi ----------------------------------------------------------------------


def test_rofi_uses_format_i(fake_run):
    cfg = Config(launcher=["rofi", "-dmenu"])
    assert launch(fake_run, cfg, completed("2\n")) == 2
    assert fake_run.calls[0]["args"] == ["rofi", "-dmenu", "-format", "i", "-p", "Tailscale"]


def test_rofi_custom_input(fake_run):
    assert launch(fake_run, Config(launcher=["rofi", "-dmenu"]), completed("-1\n")) is None


# wofi / generic: numbered lines ---------------------------------------------


def test_wofi_numbered_lines(fake_run):
    cfg = Config(launcher=["wofi", "--dmenu"])
    assert launch(fake_run, cfg, completed("4  ● server\n")) == 3
    call = fake_run.calls[0]
    assert call["args"] == ["wofi", "--dmenu", "--prompt=Tailscale"]
    assert call["input"].splitlines() == [
        "1  Connect",
        "2  Exit node: none",
        "3  ● server",
        "4  ● server",
        "5  Open admin console",
    ]


def test_numbered_width_for_many_items(fake_run):
    items = [f"item{i}" for i in range(12)]
    cfg = Config(launcher=["dmenu"])
    assert launch(fake_run, cfg, completed(" 9  item8\n"), items) == 8
    assert fake_run.calls[0]["input"].splitlines()[0] == " 1  item0"
    assert fake_run.calls[0]["args"] == ["dmenu"]


@pytest.mark.parametrize(
    "out",
    [
        "4  ● server ",  # not exactly our line
        "3  Open admin console",  # number and text don't belong together
        "● server",  # free text without number
        "9  something",
        "0  Connect",
        "",
    ],
)
def test_numbered_requires_exact_line(fake_run, out):
    assert launch(fake_run, Config(launcher=["wofi", "--dmenu"]), completed(out)) is None


def test_items_with_newlines_are_rejected(fake_run):
    with pytest.raises(ValueError):
        launcher.choose(Config(), "x", ["ok", "bad\nitem"])
    assert fake_run.calls == []


def test_empty_items_do_not_start_launcher(fake_run):
    assert launcher.choose(Config(), "x", []) is None
    assert fake_run.calls == []


def test_rofi_user_format_is_replaced(fake_run):
    cfg = Config(launcher=["rofi", "-dmenu", "-format", "s"])
    assert launch(fake_run, cfg, completed("1\n")) == 1
    args = fake_run.calls[0]["args"]
    assert args.count("-format") == 1 and args[args.index("-format") + 1] == "i"


def test_launcher_timeout_is_a_quiet_cancel(fake_run):
    import subprocess

    assert launch(fake_run, Config(), subprocess.TimeoutExpired(["fuzzel"], 300)) is None
