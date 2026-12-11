# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 The Linux Foundation

"""Fuzz check_override: "A registry override may change the port or path, never the host."

Also checks the documented limit: "Each image's repository path, below the host,
fits Docker's limit."
"""

from __future__ import annotations

import re
import sys
from importlib import import_module
from pathlib import Path
from types import ModuleType

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tests.fuzz_support import instrument_atheris_imports, seed_corpus  # noqa: E402

_REGISTRY = re.compile(
    r"[A-Za-z0-9.-]+(:[0-9]+)?(/[a-z0-9]+(([._]|__|-+)[a-z0-9]+)*)*",
    re.ASCII,
)
_RELEASE: ModuleType | None = None

SEEDS = (
    b"registry.example.org\x00registry.example.org\x00image",
    b"registry.example.org/path\x00registry.example.org\x00image",
    b"registry.example.org:5000/path\x00registry.example.org:443\x00image",
    b"registry.example.org\x00other.example.org\x00image",
    b"registry.example.org\x00\x00image",
    b"registry.example.org:5000/path\x00registry.example.org:5000\x00image",
    b"registry.example.org\x00registry.example.org\x00" + b"a" * 255,
    b"registry.example.org/path\x00registry.example.org\x00" + b"a" * 255,
    b"registry.example.org/path\x00registry.example.org\x00" + b"a" * 256,
)


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8", "surrogatepass")
    except UnicodeDecodeError:
        return data.decode("utf-8", "surrogateescape")


def _host(value: str) -> str:
    return value.partition("/")[0].partition(":")[0]


def _override_result_is_valid(value: str, allowed: str, raised: bool) -> bool:
    value_valid = bool(_REGISTRY.fullmatch(value))
    allowed_valid = bool(_REGISTRY.fullmatch(allowed))
    must_reject = bool(value) and (
        not value_valid
        or not allowed
        or not allowed_valid
        or _host(value) != _host(allowed)
    )
    return raised == must_reject


def _path_result_is_valid(registry: str, name: str, raised: bool) -> bool:
    prefix = registry.partition("/")[2]
    path = f"{prefix}/{name}" if "/" in registry else name
    return raised == (len(path) > 255)


def TestOneInput(data: bytes) -> None:
    """Check override decisions and every measured repository path."""
    fields = data.split(b"\x00", 2)
    value = _decode(fields[0]) if fields else ""
    allowed = _decode(fields[1]) if len(fields) > 1 else ""
    name = _decode(fields[2]) if len(fields) > 2 else ""
    release = _release_module()

    raised = False
    try:
        release.check_override(value, allowed, "registry", "configured", "fuzz.yaml")
    except release.ActionError:
        raised = True
    if not _override_result_is_valid(value, allowed, raised):
        raise AssertionError("check_override violated the host-pinning contract")

    for registry in (value, allowed):
        raised = False
        try:
            release.check_path_lengths(
                (registry,), [{"name": name, "version": "v1"}], "fuzz.yaml"
            )
        except release.ActionError:
            raised = True
        if not _path_result_is_valid(registry, name, raised):
            raise AssertionError("check_path_lengths violated its length contract")


def _release_module() -> ModuleType:
    global _RELEASE
    if _RELEASE is None:
        _RELEASE = import_module("scripts.release")
    return _RELEASE


def main() -> None:
    import atheris

    global _RELEASE
    with instrument_atheris_imports(atheris):
        _RELEASE = import_module("scripts.release")
    with seed_corpus(sys.argv, SEEDS):
        atheris.Setup(sys.argv, TestOneInput)
        atheris.Fuzz()


if __name__ == "__main__":
    main()
