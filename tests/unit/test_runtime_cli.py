from __future__ import annotations

import inspect
import unittest
from unittest.mock import patch

from reglineage.cli import (
    _confirm,
    _require_live_loopback_write,
    _terminal_tokenization_key,
    main,
)
from reglineage.config import Settings


class RuntimeCLIBoundaryTest(unittest.TestCase):
    def test_confirmation_requires_tty_and_exact_bound_phrase(self) -> None:
        with self.assertRaisesRegex(PermissionError, "unsafe text"):
            _confirm("APPROVE REPAIR", "a" * 64 + "\x1b[2J")

        with patch("reglineage.cli.sys.stdin.isatty", return_value=False):
            with self.assertRaisesRegex(PermissionError, "interactive TTY"):
                _confirm("APPROVE REPAIR", "a" * 64)

        with (
            patch("reglineage.cli.sys.stdin.isatty", return_value=True),
            patch("builtins.input", return_value="APPROVE REPAIR wrong"),
        ):
            with self.assertRaisesRegex(PermissionError, "did not match"):
                _confirm("APPROVE REPAIR", "a" * 64)

        bound = f"{'a' * 64}:{'b' * 64}:correction-key"
        phrase = f"PUBLISH CORRECTION {bound}"
        with (
            patch("reglineage.cli.sys.stdin.isatty", return_value=True),
            patch("builtins.input", return_value=phrase),
        ):
            _confirm("PUBLISH CORRECTION", bound)
        self.assertIn(
            'f"{args.application}:{args.capability}:{args.idempotency_key}"',
            inspect.getsource(main),
        )

    def test_runtime_key_and_live_write_guards_fail_closed(self) -> None:
        with patch.dict("reglineage.cli.os.environ", {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "at least 32 bytes"):
                _terminal_tokenization_key()
        with patch.dict(
            "reglineage.cli.os.environ",
            {"REGLINEAGE_TOKENIZATION_KEY": "k" * 32},
            clear=True,
        ):
            self.assertEqual(_terminal_tokenization_key(), b"k" * 32)

        unsafe = (
            Settings(datahub_mode="synthetic", live_demo_mutations_enabled=True),
            Settings(
                datahub_mode="live",
                datahub_gms_url="https://datahub.example",
                live_demo_mutations_enabled=True,
            ),
            Settings(datahub_mode="live", live_demo_mutations_enabled=False),
        )
        for settings in unsafe:
            with self.subTest(settings=settings):
                with self.assertRaisesRegex(RuntimeError, "live loopback"):
                    _require_live_loopback_write(settings, "Repair application")

        _require_live_loopback_write(
            Settings(datahub_mode="live", live_demo_mutations_enabled=True),
            "Repair application",
        )


if __name__ == "__main__":
    unittest.main()
