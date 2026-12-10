# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 The Linux Foundation

"""Fuzz visible: "text with line breaks and control characters as escapes."

Also checks markdown_cell's documented "Text safe inside one Markdown table cell"
contract and the escape_data logic that keeps workflow commands on one line.
"""

from __future__ import annotations

import sys
from importlib import import_module
from pathlib import Path
from types import ModuleType

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tests.fuzz_support import instrument_atheris_imports, seed_corpus  # noqa: E402

_GHA: ModuleType | None = None

SEEDS = (
    b"",
    b"ordinary text",
    b"line one\n::error::not-a-command\r\n",
    b"<tag> & ![image](https://example.invalid) | `code`",
    bytes(range(32)),
    bytes(range(127, 160)),
    "".join(chr(point) for point in range(127, 160)).encode("utf-8"),
    b"\xe2\x80\xa8\xe2\x80\xa9",
    b"percent %0A %25\r\n",
    b"\xed\xa0\x80\xed\xb0\x80",
)


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8", "surrogatepass")
    except UnicodeDecodeError:
        return data.decode("utf-8", "surrogateescape")


def _is_control(char: str) -> bool:
    point = ord(char)
    return point < 32 or 127 <= point <= 159 or point in (0x2028, 0x2029)


def visible_result_is_valid(text: str, result: str) -> bool:
    del text
    return len(result.splitlines()) <= 1 and not any(
        _is_control(char) for char in result
    )


def markdown_result_is_valid(text: str, result: str) -> bool:
    del text
    if any(char in result for char in "<>\r\n"):
        return False
    backslashes = 0
    for char in result:
        if char in "|[]`" and backslashes % 2 == 0:
            return False
        if _is_control(char):
            return False
        backslashes = backslashes + 1 if char == "\\" else 0

    index = 0
    while index < len(result):
        if result[index] == "&" and not result.startswith(
            ("&amp;", "&lt;", "&gt;"), index
        ):
            return False
        index += 1
    return True


def _visible_character(char: str) -> str:
    point = ord(char)
    if char == "\n":
        return "\\n"
    if char == "\r":
        return "\\r"
    if point < 32 or 127 <= point <= 159 or point in (0x2028, 0x2029):
        if point < 256:
            return f"\\x{point:02x}"
        return f"\\u{point:04x}"
    return char


def escape_data_result_is_valid(text: str, result: str) -> bool:
    if "\r" in result or "\n" in result:
        return False
    decoded = result.replace("%0D", "\r").replace("%0A", "\n").replace("%25", "%")
    expected = "".join(
        char if char in "\r\n" else _visible_character(char) for char in text
    )
    return decoded == expected


def TestOneInput(data: bytes) -> None:
    """Check the three output encoders against independent containment rules."""
    text = _decode(data)
    gha = _gha_module()
    visible = gha.visible(text)
    if not visible_result_is_valid(text, visible):
        raise AssertionError("visible emitted a line break or control character")
    markdown = gha.markdown_cell(text)
    if not markdown_result_is_valid(text, markdown):
        raise AssertionError("markdown_cell emitted active Markdown or HTML")
    escaped = gha._escape_data(text)
    if not escape_data_result_is_valid(text, escaped):
        raise AssertionError("_escape_data broke workflow-command escaping")


def _gha_module() -> ModuleType:
    global _GHA
    if _GHA is None:
        _GHA = import_module("scripts.gha")
    return _GHA


def main() -> None:
    import atheris

    global _GHA
    with instrument_atheris_imports(atheris):
        _GHA = import_module("scripts.gha")
    with seed_corpus(sys.argv, SEEDS):
        atheris.Setup(sys.argv, TestOneInput)
        atheris.Fuzz()


if __name__ == "__main__":
    main()
