from __future__ import annotations

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from reglineage.analytics.synthetic_data import (
    RAW_BIOMETRIC_SENTINEL,
    RAW_EMAIL_SENTINEL,
)
from reglineage.cli import main


class Phase2BDemoTest(unittest.TestCase):
    def test_cli_runs_to_result_review_without_approval_or_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            stdout = io.StringIO()
            stderr = io.StringIO()
            with patch.dict(
                os.environ,
                {"REGLINEAGE_TOKENIZATION_KEY": "x" * 40},
            ), redirect_stdout(stdout), redirect_stderr(stderr):
                result = main(
                    [
                        "--db",
                        str(Path(directory) / "phase2b-demo.db"),
                        "analytics-demo",
                    ]
                )
            self.assertEqual(result, 0, stderr.getvalue())
            output = stdout.getvalue()
            self.assertIn('"state": "RESULT_AWAITING_REVIEW"', output)
            self.assertIn("Human result review required", output)
            self.assertNotIn("RESULT_APPROVED", output)
            self.assertNotIn("PUBLISHED", output)
            self.assertNotIn(RAW_EMAIL_SENTINEL, output)
            self.assertNotIn(str(RAW_BIOMETRIC_SENTINEL), output)


if __name__ == "__main__":
    unittest.main()
