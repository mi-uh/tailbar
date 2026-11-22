#!/bin/sh
# Install or remove tailbar without make (e.g. on Fedora Atomic).
#
#   ./install.sh [install|uninstall]
#
# Environment: PREFIX (default ~/.local), BINDIR, LIBDIR, DESTDIR, PYTHON.
set -eu

cd "$(dirname "$0")"

PREFIX="${PREFIX:-$HOME/.local}"
BINDIR="${BINDIR:-$PREFIX/bin}"
LIBDIR="${LIBDIR:-$PREFIX/lib/tailbar}"
DESTDIR="${DESTDIR:-}"
PYTHON="${PYTHON:-python3}"

# LIBDIR is removed recursively: only accept a dedicated tailbar directory.
case "$LIBDIR" in
    */tailbar) ;;
    *) echo "install.sh: LIBDIR must end in /tailbar: $LIBDIR" >&2; exit 2 ;;
esac

case "${1:-install}" in
install)
    if ! "$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
        echo "install.sh: tailbar needs Python >= 3.11 ($PYTHON)" >&2
        exit 1
    fi
    # Start clean so modules removed in a newer version do not linger.
    rm -rf "$DESTDIR$LIBDIR/tailbar"
    install -d "$DESTDIR$LIBDIR/tailbar"
    install -m644 src/tailbar/*.py "$DESTDIR$LIBDIR/tailbar/"
    "$PYTHON" -m compileall -q "$DESTDIR$LIBDIR/tailbar"
    install -Dm755 tailbar "$DESTDIR$BINDIR/tailbar"
    echo "Installed $DESTDIR$BINDIR/tailbar"
    ;;
uninstall)
    rm -f "$DESTDIR$BINDIR/tailbar"
    rm -rf "$DESTDIR$LIBDIR"
    echo "Removed $DESTDIR$BINDIR/tailbar and $DESTDIR$LIBDIR"
    ;;
*)
    echo "usage: $0 [install|uninstall]" >&2
    exit 2
    ;;
esac
