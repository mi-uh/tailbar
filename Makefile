# tailbar – install / test / lint
#
#   make install                 -> ~/.local/bin/tailbar + ~/.local/lib/tailbar/
#   make install PREFIX=/opt/x   -> /opt/x/bin/tailbar  + /opt/x/lib/tailbar/
#
# install/uninstall delegate to install.sh, which also works without make.

PREFIX ?= $(HOME)/.local
BINDIR ?= $(PREFIX)/bin
LIBDIR ?= $(PREFIX)/lib/tailbar
PYTHON ?= python3

.PHONY: install uninstall test lint bench clean

INSTALL_ENV = PREFIX="$(PREFIX)" BINDIR="$(BINDIR)" LIBDIR="$(LIBDIR)" \
	DESTDIR="$(DESTDIR)" PYTHON="$(PYTHON)"

install:
	$(INSTALL_ENV) ./install.sh install

uninstall:
	$(INSTALL_ENV) ./install.sh uninstall

test:
	$(PYTHON) -m pytest

lint:
	ruff check .
	ruff format --check .

# Informational timing of `tailbar status` against a fake tailscale; no pass/fail.
bench:
	$(PYTHON) scripts/bench.py

clean:
	rm -rf build .pytest_cache .ruff_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
