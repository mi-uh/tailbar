import subprocess

import pytest

from tailbar import proc


def test_runs_without_shell_and_with_timeout(fake_run):
    fake_run.ok("out", "err")
    result = proc.run(["prog", "a b; rm -rf /"], timeout=1.5, input="x")
    assert result == proc.Result(0, "out", "err")
    call = fake_run.calls[0]
    assert call["args"] == ["prog", "a b; rm -rf /"]  # passed verbatim, never via a shell
    assert call["shell"] is False
    assert call["timeout"] == 1.5
    assert call["input"] == "x"


@pytest.mark.parametrize(
    ("exc", "message"),
    [
        (FileNotFoundError(), "Program not found: prog"),
        (PermissionError(), "Program not executable: prog"),
        (subprocess.TimeoutExpired(["prog"], 2), "Timed out after 5 s: prog"),
        (OSError(5, "I/O error"), "prog: I/O error"),
    ],
)
def test_spawn_errors(fake_run, exc, message):
    fake_run.raise_(exc)
    with pytest.raises(proc.CommandError, match=message):
        proc.run(["prog"])


def test_nonzero_exit_uses_stderr(fake_run):
    fake_run.fail("  boom\n", returncode=2)
    with pytest.raises(proc.CommandError, match=r"^prog: boom$"):
        proc.run(["prog"])


def test_nonzero_exit_without_output(fake_run):
    fake_run.fail(returncode=3)
    with pytest.raises(proc.CommandError, match="exit code 3"):
        proc.run(["prog"])


def test_nonzero_exit_unchecked(fake_run):
    fake_run.fail("boom", returncode=1)
    assert proc.run(["prog"], check=False).returncode == 1


def test_empty_command():
    with pytest.raises(proc.CommandError):
        proc.run([])


# ----------------------------------------------------------- detach_output


def test_detach_output_does_not_capture_pipes(fake_run):
    fake_run.ok()
    proc.run(["wl-copy"], input="x", detach_output=True)
    call = fake_run.calls[0]
    assert call["stdout"] is subprocess.DEVNULL
    assert hasattr(call["stderr"], "read")  # temp file, not a pipe
    assert "capture_output" not in call


def test_detach_output_reads_stderr_from_file(fake_run):
    def write_err(args):
        fake_run.calls[-1]["stderr"].write(b"no display\n")
        return subprocess.CompletedProcess(args, 1, None, None)

    fake_run.default = write_err
    with pytest.raises(proc.CommandError, match="wl-copy: no display"):
        proc.run(["wl-copy"], input="x", detach_output=True)


def test_detach_output_timeout(fake_run):
    fake_run.raise_(subprocess.TimeoutExpired(["wl-copy"], 5))
    with pytest.raises(proc.CommandTimeout):
        proc.run(["wl-copy"], detach_output=True)


# ------------------------------------------------------------------- spawn


def test_spawn_still_running_is_success(fake_popen):
    proc.spawn(["foot", "-e", "ssh", "a@b.c"])
    call = fake_popen.calls[0]
    assert call["args"] == ["foot", "-e", "ssh", "a@b.c"]
    assert call["shell"] is False
    assert call["start_new_session"] is True
    assert call["stdin"] is subprocess.DEVNULL and call["stdout"] is subprocess.DEVNULL


def test_spawn_quick_success(fake_popen):
    fake_popen.exit_code = 0
    proc.spawn(["xdg-open", "https://example.com"])


def test_spawn_quick_failure_reports_stderr(fake_popen):
    fake_popen.exit_code = 3
    fake_popen.stderr_text = "boom"
    with pytest.raises(proc.CommandError, match=r"^foot: boom$"):
        proc.spawn(["foot"])


def test_spawn_missing_program(fake_popen):
    fake_popen.error = FileNotFoundError()
    with pytest.raises(proc.CommandError, match="not found: kitty"):
        proc.spawn(["kitty"])


def test_spawn_empty():
    with pytest.raises(proc.CommandError):
        proc.spawn([])


# ------------------------------------------------------------------- debug


def test_debug_logs_commands(fake_run, monkeypatch, capsys):
    monkeypatch.setenv("TAILBAR_DEBUG", "1")
    fake_run.ok()
    proc.run(["tailscale", "set", "--exit-node=100.101.102.7"])
    assert "tailbar[debug]: run: tailscale set --exit-node=100.101.102.7" in capsys.readouterr().err


def test_no_debug_by_default(fake_run, monkeypatch, capsys):
    monkeypatch.delenv("TAILBAR_DEBUG", raising=False)
    fake_run.ok()
    proc.run(["x"])
    assert capsys.readouterr().err == ""


def test_output_is_decoded_as_utf8(fake_run):
    fake_run.ok()
    proc.run(["x"])
    proc.run(["y"], detach_output=True)
    for call in fake_run.calls:
        assert call["encoding"] == "utf-8" and call["errors"] == "replace"
