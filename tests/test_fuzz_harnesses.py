# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 The Linux Foundation

"""Replay fuzz corpus seeds and prove each oracle rejects a wrong result."""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.gha import ActionError
from tests import fuzz_containers, fuzz_escaping, fuzz_registry

_ROOT = Path(__file__).resolve().parents[1]


class HarnessReplayTest(unittest.TestCase):
    """The fuzz targets and their oracles also run without Atheris."""

    def test_seed_inputs(self) -> None:
        for seed in fuzz_containers.SEEDS:
            with self.subTest(harness="containers", seed=seed):
                fuzz_containers.TestOneInput(seed)
        for seed in fuzz_registry.SEEDS:
            with self.subTest(harness="registry", seed=seed):
                fuzz_registry.TestOneInput(seed)
        for seed in fuzz_escaping.SEEDS:
            with self.subTest(harness="escaping", seed=seed):
                fuzz_escaping.TestOneInput(seed)

    def test_container_oracle_rejects_nonstandard_json_constants(self) -> None:
        for constant in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(constant=constant):
                payload = f'\x00\x00[{{"name":"a","version":"v1","unused":{constant}}}]'
                fuzz_containers.TestOneInput(payload.encode())

    def test_container_nodes_preserve_numeric_tags_with_overrides(self) -> None:
        cases = (
            ("42", "", "!!int", "42"),
            ("-2", "1_000", "!!int", "1_000"),
            ("1.5", "", "!!float", "1.5"),
            ("1e3", "0x1F", "!!float", "0x1F"),
        )
        for number, override, tag, node_text in cases:
            with self.subTest(number=number, override=override):
                text = f'[{{"version":{number}}}]'
                # This test intentionally exercises the private node generator.
                nodes = fuzz_containers._nodes_for(  # pyright: ignore[reportPrivateUsage]
                    text, override
                )
                self.assertEqual(nodes, [[tag, "", node_text]])

    def test_container_oracle_rejects_wrong_result(self) -> None:
        self.assertFalse(
            fuzz_containers.valid_result(
                [{"name": "app", "version": "1.2.3\n"}], [("app", "1.2.3")]
            )
        )

    def test_container_oracle_rejects_unexpected_action_error(self) -> None:
        self.assertFalse(fuzz_containers.action_error_is_expected([("app", "1.2.3")]))

    def test_container_parser_converts_json_recursion_error(self) -> None:
        with patch("scripts.release.json.loads", side_effect=RecursionError):
            with self.assertRaises(ActionError):
                # This test intentionally uses the harness's private loader.
                fuzz_containers._release_module().parse_containers(  # pyright: ignore[reportPrivateUsage]
                    "[]", "fuzz.yaml"
                )

    def test_registry_oracle_rejects_wrong_host(self) -> None:
        # This test intentionally exercises the private oracle.
        valid = fuzz_registry._override_result_is_valid(  # pyright: ignore[reportPrivateUsage]
            "attacker.example", "registry.example", False
        )
        self.assertFalse(valid)

    def test_path_oracle_rejects_wrong_length_result(self) -> None:
        # This test intentionally exercises the private oracle.
        valid = fuzz_registry._path_result_is_valid(  # pyright: ignore[reportPrivateUsage]
            "registry.example", "a" * 256, False
        )
        self.assertFalse(valid)

    def test_visible_oracle_rejects_unescaped_control(self) -> None:
        self.assertFalse(fuzz_escaping.visible_result_is_valid("\x01", "\x01"))

    def test_markdown_oracle_rejects_active_cell_delimiter(self) -> None:
        self.assertFalse(fuzz_escaping.markdown_result_is_valid("a|b", "a|b"))

    def test_escape_data_oracle_rejects_unescaped_newline(self) -> None:
        self.assertFalse(fuzz_escaping.escape_data_result_is_valid("a\nb", "a\nb"))

    @unittest.skipUnless((_ROOT / ".git").exists(), "requires Git metadata")
    def test_discovery_marker_is_limited_to_harnesses(self) -> None:
        marker = ("import" + " " + "atheris").encode()
        tracked = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=_ROOT,
            check=True,
            stdout=subprocess.PIPE,
        ).stdout.split(b"\x00")
        found = sorted(
            path.decode()
            for path in tracked
            if path.endswith(b".py")
            and path
            and marker in (_ROOT / path.decode()).read_bytes()
        )
        self.assertEqual(
            found,
            [
                "tests/fuzz_containers.py",
                "tests/fuzz_escaping.py",
                "tests/fuzz_registry.py",
            ],
        )


if __name__ == "__main__":
    unittest.main()
