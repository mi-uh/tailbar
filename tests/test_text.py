import pytest

from tailbar.text import clean


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("server", "server"),
        ("a\nb", "a b"),
        ("a\r\nb\tc", "a b c"),
        ("\x1b[31mred", "[31mred"),  # ESC removed, rest is harmless text
        ("abc‮evil", "abcevil"),  # bidi override dropped
        ("zero​width", "zerowidth"),
        ("line sep para", "line sep para"),
        ("  lots   of\n\n space ", "lots of space"),
        ("Café-PC <old> & new", "Café-PC <old> & new"),  # escaping is the formatter's job
        ("", ""),
    ],
)
def test_clean(raw, expected):
    assert clean(raw) == expected


def test_clean_limit():
    assert clean("abcdefghij", 5) == "abcd…"
    assert clean("abcde", 5) == "abcde"
