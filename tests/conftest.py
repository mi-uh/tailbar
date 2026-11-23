from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tailbar.model import TailnetState, parse_status

FIXTURES = Path(__file__).parent / "fixtures"

# All fixture timestamps are relative to this moment.
NOW = datetime(2026, 11, 22, 12, 0, 0, tzinfo=UTC)


def load_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def load_state(name: str) -> TailnetState:
    return parse_status(load_fixture(name))


@dataclass
class FakeRun:
    """Stand-in for subprocess.run: records calls, returns queued responses.

    A response is a CompletedProcess, an exception instance (raised) or a
    callable taking the argument list.
    """

    responses: list[Any] = field(default_factory=list)
    default: Any = None
    calls: list[dict[str, Any]] = field(default_factory=list)

    def __call__(self, args, **kwargs):
        self.calls.append({"args": list(args), **kwargs})
        response = self.responses.pop(0) if self.responses else self.default
        if callable(response) and not isinstance(response, BaseException):
            response = response(list(args))
        if isinstance(response, BaseException):
            raise response
        if response is None:
            return subprocess.CompletedProcess(args, 0, "", "")
        return response

    def ok(self, stdout: str = "", stderr: str = "") -> FakeRun:
        self.responses.append(subprocess.CompletedProcess([], 0, stdout, stderr))
        return self

    def fail(self, stderr: str = "", returncode: int = 1, stdout: str = "") -> FakeRun:
        self.responses.append(subprocess.CompletedProcess([], returncode, stdout, stderr))
        return self

    def raise_(self, exc: BaseException) -> FakeRun:
        self.responses.append(exc)
        return self

    def status_fixture(self, name: str) -> FakeRun:
        return self.ok((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch) -> Path:
    """Never read the developer's real config; tests write here if needed."""
    config_home = tmp_path / "xdg-config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    return config_home / "tailbar" / "config.toml"


@pytest.fixture(autouse=True)
def fake_run(monkeypatch) -> FakeRun:
    """subprocess.run is always mocked; only tests/test_ssh.py runs a local /bin/sh."""
    fake = FakeRun()
    monkeypatch.setattr("tailbar.proc.subprocess.run", fake)
    return fake


@pytest.fixture
def write_config(isolated_config):
    def write(text: str) -> Path:
        isolated_config.parent.mkdir(parents=True, exist_ok=True)
        isolated_config.write_text(text, encoding="utf-8")
        return isolated_config

    return write


def route(fake: FakeRun, table: dict[tuple[str, ...], Any]) -> FakeRun:
    """Answer subprocess calls by argument prefix, e.g. {("tailscale", "down"): ...}.

    Values are CompletedProcess-like (via ok/fail helpers below), exceptions or
    callables. Unmatched calls succeed with empty output.
    """

    def dispatch(args):
        for prefix in sorted(table, key=len, reverse=True):
            if tuple(args[: len(prefix)]) == prefix:
                value = table[prefix]
                return value(args) if callable(value) else value
        return subprocess.CompletedProcess(args, 0, "", "")

    fake.default = dispatch
    return fake


def completed(stdout: str = "", stderr: str = "", returncode: int = 0):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


def fixture_text(name: str) -> str:
    return (FIXTURES / f"{name}.json").read_text(encoding="utf-8")


@dataclass
class FakePopen:
    """Stand-in for subprocess.Popen (used by proc.spawn).

    ``exit_code`` None means "still running after the grace period".
    """

    exit_code: int | None = None
    stderr_text: str = ""
    error: BaseException | None = None
    calls: list[dict[str, Any]] = field(default_factory=list)

    def __call__(self, args, **kwargs):
        if self.error is not None:
            raise self.error
        self.calls.append({"args": list(args), **kwargs})
        if self.stderr_text and kwargs.get("stderr") is not None:
            kwargs["stderr"].write(self.stderr_text.encode())
            kwargs["stderr"].flush()
        fake = self

        class _Child:
            def wait(self, timeout=None):
                if fake.exit_code is None:
                    raise subprocess.TimeoutExpired(args, timeout)
                return fake.exit_code

        return _Child()


@pytest.fixture(autouse=True)
def fake_popen(monkeypatch) -> FakePopen:
    fake = FakePopen()
    monkeypatch.setattr("tailbar.proc.subprocess.Popen", fake)
    return fake
