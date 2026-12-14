# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 The Linux Foundation

"""Fuzz the documented contract: "Validate yq's JSON for ``containers``;
return {name, version} pairs."
"""

from __future__ import annotations

import json
import math
import re
import sys
from decimal import Decimal, InvalidOperation
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import cast

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tests.fuzz_support import instrument_atheris_imports, seed_corpus  # noqa: E402

_MODES = ("literal", "yaml", "refuse")
_NODE_OVERRIDES = ("", "1_000", "0x1F")
_JSON_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?")
_NAME_COMPONENT = re.compile(r"[a-z0-9]+(?:(?:[._]|__|-+)[a-z0-9]+)*", re.ASCII)
_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,127}", re.ASCII)
_release: ModuleType | None = None


def _seed(mode: int, node_override: int, text: str) -> bytes:
    return bytes((mode, node_override)) + text.encode()


_FIXTURE_JSON = (
    '[{"name":"Bad Name!","version":"1.2.3"}]',
    "[42]",
    '[{"name":"example/app","version":"1.2.3","platform":"linux/amd64"}]',
    '[{"name":"example/app","version":"1.2.3"}]',
    '[{"name":"example/app","version":"1.2.3"}]',
    '[{"name":"example/app","version":"1.2.3"}]',
    '[{"name":"example/dmi-plugin","version":"1.5.0-SNAPSHOT-20260101T000000Z"}]',
    '[{"name":"example/datarouter/prov","version":"2.1.15"},'
    '{"name":"example/datarouter/node","version":"2.1.15"}]',
    '[{"name":"example/java11","version":"latest"}]',
    '[{"name":"example/org.example.simulators.pnf-simulator",'
    '"version":"1.0.6-STAGING-latest"}]',
    '[{"name":"example/policy-api","version":"2.0.0"}]',
    '[{"name":"example-bouncer","version":"1.0.0"}]',
    '[{"name":"example-capif","version":"1.4.0"}]',
    '[{"name":"example-ml","version":"1.0.0"}]',
    '[{"name":"example/app","version":"1.2.3"}]',
    '[{"name":"example/app","version":"1.2.3"}]',
    '[{"name":"example/app","version":"1.2.3"}]',
)

SEEDS = tuple(_seed(index % 3, 0, text) for index, text in enumerate(_FIXTURE_JSON)) + (
    _seed(0, 0, '[{"name":"a","version":1.10}]'),
    _seed(1, 0, '[{"name":"a","version":0e999999999999999999}]'),
    _seed(0, 1, '[{"name":"a","version":1000}]'),
    _seed(0, 2, '[{"name":"a","version":31}]'),
    _seed(2, 0, '[{"name":"a","version":1.10}]'),
    _seed(0, 0, '[{"name":"a","version":"v1","unused":NaN}]'),
    _seed(0, 0, '[{"name":"a","version":"v1","unused":Infinity}]'),
    _seed(0, 0, '[{"name":"a","version":"v1","unused":-Infinity}]'),
    _seed(0, 0, '[{"name":"a","version":' + "1" * 4300 + "}]"),
    _seed(1, 1, '[{"name":"a","version":' + "1" * 4301 + "}]"),
    _seed(1, 0, "[" + "[" * 1000 + "0" + "]" * 1000 + "]"),
    _seed(2, 0, '[{"name":"a","version":"v1"},{"name":"b","version":"1.2"}]'),
)


def _reject_nonstandard_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant: {value}")


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8", "surrogatepass")
    except UnicodeDecodeError:
        return data.decode("utf-8", "surrogateescape")


def _nodes_for(text: str, override: str) -> list[list[str]]:
    def number(raw: str) -> tuple[str, str]:
        return ("number", raw)

    try:
        containers: object = json.loads(
            text,
            parse_int=number,
            parse_float=number,
            parse_constant=_reject_nonstandard_constant,
        )
    except (ValueError, RecursionError):
        return []
    if not isinstance(containers, list):
        return []

    result: list[list[str]] = []
    override_used = False
    for entry in cast(list[object], containers):
        fields = cast(dict[str, object], entry) if isinstance(entry, dict) else {}
        version = fields.get("version")
        if isinstance(version, tuple):
            parts = cast(tuple[object, ...], version)
            if len(parts) == 2:
                _, node_text = cast(tuple[str, str], parts)
                tag = "!!float" if any(char in node_text for char in ".eE") else "!!int"
                if override and not override_used:
                    node_text = override
                    override_used = True
                result.append([tag, "", node_text])
            else:
                result.append(["!!str", "", ""])
        elif isinstance(version, str):
            result.append(["!!str", "double", version])
        else:
            result.append(["!!str", "", ""])
    return result


def _literal_number(raw: str, node_text: str) -> str:
    lexical = raw
    if _JSON_NUMBER.fullmatch(node_text):
        if any(char in node_text for char in ".eE"):
            lexical = node_text
        elif len(node_text) <= 20:
            integer = int(node_text)
            if -(2**63) <= integer < 2**63:
                lexical = node_text
    try:
        return str(Decimal(lexical))
    except InvalidOperation:
        return ""


def _yaml_number(node_text: str) -> str | None:
    if node_text == "1_000":
        return node_text
    if node_text.lower().startswith(("0x", "+0x", "-0x")):
        try:
            return str(int(node_text, 0))
        except ValueError:
            return None
    if any(char in node_text for char in ".eE"):
        try:
            value = float(node_text)
        except ValueError:
            return None
        if not math.isfinite(value):
            return None
        return str(Decimal(repr(value)))
    try:
        return str(int(node_text, 10))
    except ValueError:
        return None


def _expected_fields(
    text: str, mode: str, nodes: list[list[str]]
) -> list[tuple[str, str]] | None:
    def number(raw: str) -> tuple[str, str]:
        return ("number", raw)

    try:
        containers: object = json.loads(
            text,
            parse_int=number,
            parse_float=number,
            parse_constant=_reject_nonstandard_constant,
        )
    except (ValueError, RecursionError):
        return None
    if not isinstance(containers, list) or not containers:
        return None

    expected: list[tuple[str, str]] = []
    seen: set[str] = set()
    for index, entry in enumerate(cast(list[object], containers)):
        if not isinstance(entry, dict):
            return None
        fields = cast(dict[str, object], entry)
        name = fields.get("name")
        if not isinstance(name, str) or name in seen:
            return None
        if any(not _NAME_COMPONENT.fullmatch(part) for part in name.split("/")):
            return None
        seen.add(name)
        version = fields.get("version")
        if isinstance(version, str):
            if not _TAG.fullmatch(version):
                return None
            expected.append((name, version))
            continue
        if not isinstance(version, tuple) or mode == "refuse":
            return None
        parts = cast(tuple[object, ...], version)
        if len(parts) != 2:
            return None
        raw = cast(tuple[str, str], parts)[1]
        node_text = nodes[index][2] if index < len(nodes) else raw
        rendered = (
            _literal_number(raw, node_text)
            if mode == "literal"
            else _yaml_number(node_text)
        )
        if rendered is None or not _TAG.fullmatch(rendered):
            return None
        expected.append((name, rendered))
    return expected


def valid_result(result: object, expected: list[tuple[str, str]] | None) -> bool:
    """Check result shape, all planted names, string versions and tag grammar."""
    if expected is None or type(result) is not list or not result:
        return False
    entries = cast(list[object], result)
    if len(entries) != len(expected):
        return False

    names: set[str] = set()
    for entry, (expected_name, expected_version) in zip(entries, expected, strict=True):
        if type(entry) is not dict:
            return False
        fields = cast(dict[str, object], entry)
        if set(fields) != {"name", "version"}:
            return False
        name, version = fields["name"], fields["version"]
        if type(name) is not str or name != expected_name or name in names:
            return False
        if any(not _NAME_COMPONENT.fullmatch(part) for part in name.split("/")):
            return False
        if type(version) is not str or not _TAG.fullmatch(version):
            return False
        if version != expected_version:
            return False
        names.add(name)
    return True


def action_error_is_expected(expected: list[tuple[str, str]] | None) -> bool:
    """Only inputs the independent model rejects may raise ActionError."""
    return expected is None


def TestOneInput(data: bytes) -> None:
    """Parse one fuzz input and enforce the documented return contract."""
    if not data:
        mode, override, raw = "literal", "", b""
    else:
        mode = _MODES[data[0] % len(_MODES)]
        selector = data[1] % len(_NODE_OVERRIDES) if len(data) > 1 else 0
        override = _NODE_OVERRIDES[selector]
        raw = data[2:] if len(data) > 1 else data[1:]
    text = _decode(raw)
    nodes = _nodes_for(text, override)
    expected = _expected_fields(text, mode, nodes)
    try:
        result = _release_module().parse_containers(
            text, "fuzz.yaml", mode, lambda: nodes
        )
    except _release_module().ActionError as error:
        if not action_error_is_expected(expected):
            raise AssertionError(
                "parse_containers rejected a valid container list"
            ) from error
        return
    if not valid_result(result, expected):
        raise AssertionError("parse_containers returned an invalid container list")


def _release_module() -> ModuleType:
    global _release
    if _release is None:
        _release = import_module("scripts.release")
    return _release


def main() -> None:
    import atheris

    global _release
    with instrument_atheris_imports(atheris):
        _release = import_module("scripts.release")
    with seed_corpus(sys.argv, SEEDS):
        atheris.Setup(sys.argv, TestOneInput)
        atheris.Fuzz()


if __name__ == "__main__":
    main()
