import pytest

from tailbar import __version__
from tailbar.cli import _FAST_STATUS, build_parser, main
from tests.conftest import NOW


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"tailbar {__version__}"


@pytest.mark.parametrize(
    "argv",
    [["status"], ["status", "--format", "waybar"], ["status", "--format=waybar"]],
)
def test_status_fast_path_skips_argparse(monkeypatch, fake_run, capsys, argv):
    def no_parser():
        raise AssertionError("argparse must not be built for plain status calls")

    monkeypatch.setattr("tailbar.cli.build_parser", no_parser)
    fake_run.status_fixture("connected")
    assert main(argv) == 0
    assert '"class": "connected"' in capsys.readouterr().out


def test_status_help_still_uses_argparse(capsys):
    with pytest.raises(SystemExit):
        main(["status", "--help"])
    assert "--format" in capsys.readouterr().out


class _FrozenDatetime:
    """datetime replacement so both runs render identical relative times."""

    @staticmethod
    def now(tz=None):
        return NOW


@pytest.mark.parametrize("fixture", ["connected", "exit_node", "special_chars", "needs_login"])
@pytest.mark.parametrize(
    "argv",
    [["status"], ["status", "--format", "waybar"], ["status", "--format=waybar"]],
)
def test_fast_path_matches_argparse_path(monkeypatch, fake_run, capsys, fixture, argv):
    monkeypatch.setattr("tailbar.cli.datetime", _FrozenDatetime)

    fake_run.status_fixture(fixture)
    assert main(argv) == 0
    fast = capsys.readouterr()

    fake_run.status_fixture(fixture)
    args = build_parser().parse_args(argv)
    assert args.func(args) == 0
    slow = capsys.readouterr()

    assert fast == slow
    assert fake_run.calls[0] == fake_run.calls[1]


def test_fast_path_matches_argparse_path_on_error(monkeypatch, fake_run, capsys):
    fake_run.raise_(FileNotFoundError())
    main(["status"])
    fast = capsys.readouterr()
    fake_run.raise_(FileNotFoundError())
    args = build_parser().parse_args(["status"])
    args.func(args)
    assert fast == capsys.readouterr()


def test_fast_path_table_only_contains_valid_invocations():
    # Every fast-path argv must also be accepted by argparse with the same format.
    for argv, fmt in _FAST_STATUS.items():
        args = build_parser().parse_args(list(argv))
        assert (args.command, args.format) == ("status", fmt)
