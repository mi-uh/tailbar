"""Cleaning of untrusted strings (peer names, OS, tailnet) before display."""

from __future__ import annotations

import unicodedata


def clean(text: str, limit: int | None = None) -> str:
    """Single-line, printable version of ``text``.

    Control characters and line/paragraph separators become spaces, format
    characters (zero-width, bidi overrides) are dropped, whitespace runs are
    collapsed. With ``limit`` the result is cut to that many characters.
    """
    out = []
    for ch in text:
        category = unicodedata.category(ch)
        if category in ("Cc", "Zl", "Zp"):
            out.append(" ")
        elif category == "Cf":
            continue
        else:
            out.append(ch)
    result = " ".join("".join(out).split())
    if limit is not None and len(result) > limit:
        result = result[: max(limit - 1, 0)].rstrip() + "…"
    return result
