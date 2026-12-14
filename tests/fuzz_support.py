# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 The Linux Foundation

"""Small helpers shared by the standalone Atheris harnesses."""

from __future__ import annotations

import tempfile
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path


def instrument_atheris_imports(module: object) -> AbstractContextManager[None]:
    """Return Atheris' runtime import instrumenter without relying on stubs."""
    instrument: Callable[[], AbstractContextManager[None]] = vars(module)[
        "instrument_imports"
    ]
    return instrument()


@contextmanager
def seed_corpus(
    arguments: list[str], seeds: tuple[bytes, ...]
) -> Generator[None, None, None]:
    """Append a temporary seed directory unless an input file was named."""
    if any(Path(argument).is_file() for argument in arguments[1:]):
        yield
        return

    with tempfile.TemporaryDirectory(prefix="release-fuzz-") as directory:
        for index, seed in enumerate(seeds):
            Path(directory, f"seed-{index:04}").write_bytes(seed)
        arguments.append(directory)
        try:
            yield
        finally:
            arguments.pop()
