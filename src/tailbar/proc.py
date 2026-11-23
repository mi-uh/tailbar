"""Thin wrapper around subprocess – the only place that spawns programs.

Every call uses an argument list (never a shell) and a timeout. Failures are
turned into :class:`CommandError` with a message fit for a notification.
"""

from __future__ import annotations

import contextlib
import shlex
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass

from tailbar.log import debug

DEFAULT_TIMEOUT = 5.0
SPAWN_GRACE = 0.5


class CommandError(Exception):
    """A program could not be run or exited unsuccessfully."""


class CommandTimeout(CommandError):
    """The program did not finish within its timeout (it has been killed)."""


class CommandExited(CommandError):
    """A spawned program started but exited with an error within the grace period."""


@dataclass(frozen=True)
class Result:
    returncode: int
    stdout: str
    stderr: str


def _spawn_error(exc: OSError, program: str) -> CommandError:
    if isinstance(exc, FileNotFoundError):
        return CommandError(f"Program not found: {program}")
    if isinstance(exc, PermissionError):
        return CommandError(f"Program not executable: {program}")
    return CommandError(f"{program}: {exc.strerror or exc}")


def _failure(program: str, result: Result, cls: type[CommandError] = CommandError) -> CommandError:
    detail = result.stderr.strip() or result.stdout.strip() or f"exit code {result.returncode}"
    return cls(f"{program}: {detail}")


def run(
    args: Sequence[str],
    *,
    timeout: float = DEFAULT_TIMEOUT,
    input: str | None = None,
    check: bool = True,
    detach_output: bool = False,
) -> Result:
    """Run ``args`` and return its output.

    ``detach_output=True`` is for programs that fork a background child which
    inherits stdout/stderr (wl-copy, xclip): stdout is discarded and stderr
    goes to a temporary file, so we only wait for the program itself, not for
    its child to close a pipe.

    Raises :class:`CommandError` if the program is missing, times out or – with
    ``check=True`` – exits with a non-zero status.
    """
    args = list(args)
    if not args:
        raise CommandError("No program configured")
    debug(f"run: {shlex.join(args)}")
    # tempfile is imported lazily: it pulls in shutil, too slow for `status`.
    if detach_output:
        import tempfile

        errctx = tempfile.TemporaryFile()  # noqa: SIM115 - entered by the `with` below
    else:
        errctx = contextlib.nullcontext()
    with errctx as errfile:
        try:
            if detach_output:
                cp = subprocess.run(
                    args,
                    input=input,
                    stdout=subprocess.DEVNULL,
                    stderr=errfile,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout,
                    check=False,
                    shell=False,
                )
            else:
                cp = subprocess.run(
                    args,
                    input=input,
                    capture_output=True,
                    text=True,
                    # tailscale prints UTF-8; don't depend on the locale.
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout,
                    check=False,
                    shell=False,
                )
        except subprocess.TimeoutExpired:
            raise CommandTimeout(f"Timed out after {timeout:g} s: {args[0]}") from None
        except OSError as exc:
            raise _spawn_error(exc, args[0]) from None

        stderr = cp.stderr if isinstance(cp.stderr, str) else ""
        if errfile is not None and not stderr:
            errfile.seek(0)
            stderr = errfile.read().decode("utf-8", errors="replace")
    stdout = cp.stdout if isinstance(cp.stdout, str) else ""
    result = Result(cp.returncode, stdout, stderr)
    if check and result.returncode != 0:
        raise _failure(args[0], result)
    return result


def spawn(args: Sequence[str], *, grace: float = SPAWN_GRACE) -> None:
    """Start a long-running program (terminal, browser) detached from us.

    Waits ``grace`` seconds to catch programs that fail immediately; a program
    still running after that counts as started.
    """
    args = list(args)
    if not args:
        raise CommandError("No program configured")
    debug(f"spawn: {shlex.join(args)}")
    import tempfile

    with tempfile.TemporaryFile() as errfile:
        try:
            child = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=errfile,
                start_new_session=True,
                shell=False,
            )
        except OSError as exc:
            raise _spawn_error(exc, args[0]) from None
        try:
            returncode = child.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            return  # still running: started successfully
        if returncode != 0:
            errfile.seek(0)
            stderr = errfile.read().decode("utf-8", errors="replace")
            raise _failure(args[0], Result(returncode, "", stderr), CommandExited)
