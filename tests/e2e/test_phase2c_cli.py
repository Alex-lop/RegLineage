from __future__ import annotations

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from reglineage.analytics.synthetic_data import RAW_BIOMETRIC_SENTINEL, RAW_EMAIL_SENTINEL
from reglineage.cli import main

ANALYSIS_ID = "analytics:fitness-retention-2026-07"
REVIEWER = "urn:li:corpuser:reglineage_probe_privacy_owner"


class Phase2CCLITest(unittest.TestCase):
    def test_explicit_result_approval_publish_show_and_duplicate(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db = str(Path(directory) / "phase2c-cli.db")
            stdout = io.StringIO()
            stderr = io.StringIO()
            with patch.dict(
                os.environ, {"REGLINEAGE_TOKENIZATION_KEY": "x" * 40}
            ), redirect_stdout(stdout), redirect_stderr(stderr):
                self.assertEqual(main(["--db", db, "analytics-demo"]), 0)
                self.assertEqual(
                    main(
                        [
                            "--db",
                            db,
                            "analytics-approve-result",
                            ANALYSIS_ID,
                            "--reviewer",
                            REVIEWER,
                            "--rationale",
                            "Reviewed final aggregate and limitations.",
                        ]
                    ),
                    0,
                )
                publish_args = [
                    "--db",
                    db,
                    "--in-memory-publisher",
                    "analytics-publish",
                    ANALYSIS_ID,
                    "--requested-by",
                    REVIEWER,
                    "--idempotency-key",
                    "phase2c-cli-idempotency",
                ]
                self.assertEqual(main(publish_args), 0)
                self.assertEqual(main(publish_args), 0)
                self.assertEqual(
                    main(["--db", db, "analytics-show-publication", ANALYSIS_ID]),
                    0,
                )
            self.assertEqual(stderr.getvalue(), "")
            output = stdout.getvalue()
            self.assertIn('"state": "RESULT_AWAITING_REVIEW"', output)
            self.assertIn('"state": "RESULT_APPROVED"', output)
            self.assertIn('"state": "PUBLISHED"', output)
            self.assertIn('"was_duplicate": true', output)
            self.assertIn("reglineage_probe_week_2_abandonment", output)
            self.assertNotIn(RAW_EMAIL_SENTINEL, output)
            self.assertNotIn(str(RAW_BIOMETRIC_SENTINEL), output)


if __name__ == "__main__":
    unittest.main()
