"""SSH target validation and the wrapper script that runs inside the terminal."""

import dataclasses
import os
import subprocess
import textwrap

import pytest

from tailbar import actions
from tailbar.config import Config
from tests.conftest import load_state

# conftest replaces subprocess.run/Popen for every test so no real program can
# start by accident. These tests deliberately run /bin/sh with a fake `ssh`
# script in a temp dir (no network), so keep a reference to the real Popen.
_REAL_POPEN = subprocess.Popen

SERVER = next(p for p in load_state("connected").peers if p.name == "server")


def peer_with_dns(dns):
    return dataclasses.replace(SERVER, dns_name=dns)


# ---------------------------------------------------------------- ssh_target


def test_target_without_user_is_bare_host():
    assert actions.ssh_target(Config(), SERVER) == "server.tail1a2b3c.ts.net"


def test_target_with_user():
    assert actions.ssh_target(Config(ssh_user="root"), SERVER) == "root@server.tail1a2b3c.ts.net"


@pytest.mark.parametrize("dns", ["-oProxyCommand=x.ts.net", "server", "", "a b.ts.net"])
def test_target_rejects_invalid_host(dns):
    with pytest.raises(ValueError, match="Invalid MagicDNS name"):
        actions.ssh_target(Config(), peer_with_dns(dns))


@pytest.mark.parametrize("user", ["-oProxyCommand=x", "bad user", "a@b", "x;y"])
def test_target_rejects_invalid_user(user):
    with pytest.raises(ValueError, match="Invalid SSH user"):
        actions.ssh_target(Config(ssh_user=user), SERVER)


# ------------------------------------------------------- wrapper script (real sh)

needs_sh = pytest.mark.skipif(not os.path.exists("/bin/sh"), reason="needs /bin/sh")


def run_wrapper(tmp_path, ssh_exit=None, target="server.tail1a2b3c.ts.net"):
    """Run SSH_WRAPPER with a fake ssh (or none if ssh_exit is None)."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    if ssh_exit is not None:
        fake = bindir / "ssh"
        fake.write_text(
            textwrap.dedent(
                f"""\
                #!/bin/sh
                printf 'argv:'; for a in "$@"; do printf ' [%s]' "$a"; done; echo
                exit {ssh_exit}
                """
            )
        )
        fake.chmod(0o755)
    child = _REAL_POPEN(
        ["/bin/sh", "-c", actions.SSH_WRAPPER, "tailbar-ssh", target],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env={**os.environ, "PATH": str(bindir)},
        text=True,
    )
    out, _ = child.communicate("\n", timeout=10)  # "\n" = pressing Enter
    return child.returncode, out


@needs_sh
def test_wrapper_passes_target_after_double_dash(tmp_path):
    code, out = run_wrapper(tmp_path, ssh_exit=0)
    assert code == 0
    assert "argv: [--] [server.tail1a2b3c.ts.net]" in out
    assert "Press Enter" not in out  # normal logout closes the window


@needs_sh
def test_wrapper_keeps_window_open_on_ssh_error(tmp_path):
    code, out = run_wrapper(tmp_path, ssh_exit=255)
    assert code == 255
    assert "ssh exited with 255 (connection lost or login failed)" in out
    assert "Press Enter to close" in out


@needs_sh
def test_wrapper_closes_on_remote_exit_status(tmp_path):
    code, out = run_wrapper(tmp_path, ssh_exit=3)
    assert code == 3
    assert "Press Enter" not in out


@needs_sh
def test_wrapper_remote_127_is_not_reported_as_missing_ssh(tmp_path):
    # 127 can be the status of the last remote command; ssh exists here.
    code, out = run_wrapper(tmp_path, ssh_exit=127)
    assert code == 127
    assert "not found" not in out and "Press Enter" not in out


@needs_sh
def test_wrapper_reports_missing_ssh(tmp_path):
    code, out = run_wrapper(tmp_path, ssh_exit=None)
    assert code == 127
    assert "ssh not found. Press Enter to close" in out


@needs_sh
def test_wrapper_never_executes_the_target(tmp_path):
    marker = tmp_path / "pwned"
    code, out = run_wrapper(tmp_path, ssh_exit=0, target=f"x; touch {marker}; $(touch {marker})")
    assert code == 0
    assert not marker.exists()
    assert out.count("[") == 2  # exactly two argv elements reached ssh
